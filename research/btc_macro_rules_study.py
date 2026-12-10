"""BTC vs US rates / news sentiment, and strict buy-sell rules — see PREREGISTERED_btc_macro_rules.md.
Usage: python -I research/btc_macro_rules_study.py <data_dir> <out_json>"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import norm, spearmanr

BUY_COST = 0.002111 + 0.00015
SELL_COST = 0.004211 + 0.00015
START = pd.Timestamp("2018-07-01")
SPLIT = pd.Timestamp("2023-01-01")
N_TRIALS = 111
G = 0.5772156649


def series(path, col=1):
    rows = json.loads(Path(path).read_text())
    return pd.Series({pd.Timestamp(r[0]): float(r[col]) for r in rows}).sort_index()


def ohlc(path):
    rows = json.loads(Path(path).read_text())
    df = pd.DataFrame(rows, columns=["d", "o", "h", "l", "c"])
    df["d"] = pd.to_datetime(df["d"])
    return df.set_index("d").sort_index().iloc[:-1]  # drop the unfinished last bar


def load(data):
    idr, usd = ohlc(data / "btcidr_1d.json"), ohlc(data / "btcusdt_1d.json")
    cal = pd.date_range("2017-01-01", idr.index[-1], freq="D")
    fed = series(data / "fed_target.json", 2).reindex(cal).ffill().shift(1)   # dated <= t-1
    y2 = series(data / "ust2y.json").reindex(cal).ffill().shift(1)            # dated <= t-1
    fng = series(data / "fng.json").reindex(cal).ffill()
    sig = pd.DataFrame({"fed": fed, "fed_chg180": fed - fed.shift(180), "y2": y2,
                        "y2_chg90": y2 - y2.shift(90), "fng": fng}, index=cal)
    return idr, usd, sig, series(data / "fed_target.json", 2)


def simulate(px, entry, close_exit=None, stop=None, tp=None, trail=None):
    """Long/flat engine. entry/close_exit: boolean Series at the daily close.
    stop/tp: fractions of entry price (e.g. 0.98 / 1.02); trail: fraction of highest close since entry."""
    px = px[px.index >= START]
    entry = entry.reindex(px.index).fillna(False).to_numpy()
    cx = (close_exit.reindex(px.index).fillna(False).to_numpy() if close_exit is not None
          else np.zeros(len(px), bool))
    o, h, lo, c = (px[k].to_numpy() for k in "ohlc")
    cash, units, in_pos, e_px, e_i, e_eq, mx = 1.0, 0.0, False, 0.0, 0, 0.0, 0.0
    eq, trips = np.empty(len(px)), []

    def close_trip(i, fill):
        nonlocal cash, units, in_pos
        cash = units * fill * (1 - SELL_COST)
        trips.append((px.index[e_i], px.index[i], cash / e_eq - 1))
        units, in_pos = 0.0, False

    for i in range(len(px)):
        if in_pos and i > e_i:
            s_lvl = max(e_px * stop if stop else 0.0, mx * trail if trail else 0.0)
            if s_lvl > 0 and lo[i] <= s_lvl:
                close_trip(i, min(o[i], s_lvl))
            elif tp and h[i] >= e_px * tp:
                close_trip(i, max(o[i], e_px * tp))
        if in_pos and i > e_i and cx[i]:
            close_trip(i, c[i])
        elif not in_pos and entry[i] and not cx[i]:
            e_eq, e_px, e_i, mx = cash, c[i], i, c[i]
            units, cash, in_pos = cash * (1 - BUY_COST) / c[i], 0.0, True
        if in_pos:
            mx = max(mx, c[i])
        eq[i] = units * c[i] if in_pos else cash
    eqs = pd.Series(eq, index=px.index)
    return eqs, pd.DataFrame(trips, columns=["entry", "exit", "net"])


def perf(eqs, trips, a=None, b=None):
    e = eqs
    if a is not None:
        e = e[e.index >= a]
    if b is not None:
        e = e[e.index < b]
    r = e.pct_change().dropna()
    t = trips
    if a is not None:
        t = t[t["entry"] >= a]
    if b is not None:
        t = t[t["entry"] < b]
    years = len(e) / 365.25
    return {"cagr": float((e.iloc[-1] / e.iloc[0]) ** (1 / years) - 1),
            "sharpe": float(r.mean() / r.std() * np.sqrt(365)) if r.std() > 0 else 0.0,
            "max_dd": float((e / e.cummax() - 1).min()),
            "invested_share": float((r != 0).mean()),
            "round_trips_per_year": float(len(t) / years),
            "mean_net_per_round_trip": float(t["net"].mean()) if len(t) else 0.0,
            "win_rate": float((t["net"] > 0).mean()) if len(t) else 0.0}


def event_study(usd, fed_raw):
    c = usd["c"]
    chg = fed_raw.diff()
    ev = chg[chg != 0].dropna()
    ev = ev[ev.index >= pd.Timestamp("2017-12-01")]
    rows = []
    for eff, d in ev.items():
        dec = eff - pd.Timedelta(days=1)
        base = dec - pd.Timedelta(days=1)
        if base not in c.index:
            continue
        row = {"decision": str(dec.date()), "change_pp": float(d)}
        for k in (1, 7, 30):
            t = dec + pd.Timedelta(days=k)
            row[f"d{k}"] = float(c[t] / c[base] - 1) if t in c.index else None
        rows.append(row)
    e = pd.DataFrame(rows)
    out = {"events": rows}
    for name, m in (("cuts", e["change_pp"] < 0), ("hikes", e["change_pp"] > 0)):
        out[name] = {"n": int(m.sum())}
        for k in (1, 7, 30):
            x = e.loc[m, f"d{k}"].dropna()
            out[name][f"d{k}"] = {"n": int(len(x)), "mean": float(x.mean()), "median": float(x.median()),
                                  "share_up": float((x > 0).mean())}
    out["all_days"] = {}
    for k in (1, 7, 30):
        x = (c.shift(-k) / c.shift(1) - 1).dropna()
        x = x[x.index >= pd.Timestamp("2017-12-01")]
        out["all_days"][f"d{k}"] = {"mean": float(x.mean()), "median": float(x.median()),
                                    "share_up": float((x > 0).mean())}
    return out


def bucket_stats(x):
    return {"n_days": int(len(x)), "mean": float(x.mean()), "median": float(x.median()),
            "share_up": float((x > 0).mean())}


def predict_study(usd, sig):
    c = usd["c"]
    df = sig.reindex(c.index).copy()
    df["fwd30"] = c.shift(-30) / c - 1
    df = df[df.index >= pd.Timestamp("2018-02-01")].dropna(subset=["fwd30"])
    masks = {"fed_easing": df["fed_chg180"] < 0, "fed_unchanged": df["fed_chg180"] == 0,
             "fed_tightening": df["fed_chg180"] > 0,
             "y2_falling": df["y2_chg90"] < 0, "y2_rising": df["y2_chg90"] >= 0,
             "fng_<=20": df["fng"] <= 20, "fng_21_49": (df["fng"] > 20) & (df["fng"] < 50),
             "fng_50_74": (df["fng"] >= 50) & (df["fng"] < 75), "fng_>=75": df["fng"] >= 75,
             "all": pd.Series(True, index=df.index)}
    out = {"buckets": {}}
    for per, m in (("all", pd.Series(True, index=df.index)), ("A_2018_22", df.index < SPLIT),
                   ("B_2023_26", df.index >= SPLIT)):
        out["buckets"][per] = {k: bucket_stats(df.loc[v & m, "fwd30"]) for k, v in masks.items() if (v & m).sum() > 0}
    blocks = df.iloc[::30]
    out["spearman_nonoverlapping_30d"] = {}
    for col in ("fed_chg180", "y2_chg90", "fng"):
        for per, b in (("all", blocks), ("A_2018_22", blocks[blocks.index < SPLIT]),
                       ("B_2023_26", blocks[blocks.index >= SPLIT])):
            s = spearmanr(b[col], b["fwd30"])
            out["spearman_nonoverlapping_30d"][f"{col}|{per}"] = {"rho": float(s.statistic), "p": float(s.pvalue),
                                                                  "n": int(len(b))}
    return out


def main(data, dest):
    idr, usd, sig, fed_raw = load(data)
    s = sig.reindex(idr.index)
    c = idr["c"]
    ret1, mom21 = c.pct_change(), c / c.shift(21) - 1
    y2fall = s["y2_chg90"] < 0
    fed_ok = s["fed_chg180"] <= 0
    rules = {
        "BUYHOLD": dict(entry=pd.Series(True, index=c.index)),
        "T21": dict(entry=mom21 > 0, close_exit=~(mom21 > 0)),
        "M1_RATE_FALLING": dict(entry=y2fall, close_exit=~y2fall),
        "M2_FED_NOT_TIGHTENING": dict(entry=fed_ok, close_exit=~fed_ok),
        "M3_FEAR_BUY": dict(entry=s["fng"] <= 20, close_exit=s["fng"] >= 50),
        "M4_GREED_FOLLOW": dict(entry=s["fng"] >= 50, close_exit=~(s["fng"] >= 50)),
        "M5_TREND_AND_RATE": dict(entry=(mom21 > 0) & y2fall, close_exit=~((mom21 > 0) & y2fall)),
        "P1_DIP2_TP2_SL2": dict(entry=ret1 <= -0.02, stop=0.98, tp=1.02),
        "P2_DIP2_TP4_SL2": dict(entry=ret1 <= -0.02, stop=0.98, tp=1.04),
        "P3_DIP5_TP5_SL5": dict(entry=ret1 <= -0.05, stop=0.95, tp=1.05),
        "P4_TREND_SL2": dict(entry=mom21 > 0, close_exit=~(mom21 > 0), stop=0.98),
        "P5_UP2_TRAIL2": dict(entry=ret1 >= 0.02, trail=0.98),
    }
    res, daily = {}, {}
    end = c.index[-1] + pd.Timedelta(days=1)
    for name, kw in rules.items():
        eqs, trips = simulate(idr, **kw)
        res[name] = {"all": perf(eqs, trips), "A_2018_22": perf(eqs, trips, START, SPLIT),
                     "B_2023_26": perf(eqs, trips, SPLIT, end)}
        daily[name] = eqs.pct_change().dropna()
    trials = [k for k in rules if k not in ("BUYHOLD", "T21")]
    sr = {k: daily[k].mean() / daily[k].std() for k in trials}
    sr0 = np.std(list(sr.values()), ddof=1) * ((1 - G) * norm.ppf(1 - 1 / N_TRIALS)
                                               + G * norm.ppf(1 - 1 / (N_TRIALS * np.e)))
    verdict = {}
    for k in trials:
        d = daily[k]
        res[k]["dsr_N111"] = float(norm.cdf((sr[k] - sr0) * np.sqrt(len(d) - 1)
                                            / np.sqrt(1 - d.skew() * sr[k] + (d.kurt() + 2) / 4 * sr[k] ** 2)))
        checks = {"net_CAGR>0_both_halves": res[k]["A_2018_22"]["cagr"] > 0 and res[k]["B_2023_26"]["cagr"] > 0,
                  "Sharpe>=T21+0.10_full": res[k]["all"]["sharpe"] >= res["T21"]["all"]["sharpe"] + 0.10,
                  "Sharpe>=T21_half_B": res[k]["B_2023_26"]["sharpe"] >= res["T21"]["B_2023_26"]["sharpe"],
                  "DSR>=0.95": res[k]["dsr_N111"] >= 0.95}
        verdict[k] = {"shadow_candidate": bool(all(checks.values())), "checks": {a: bool(b) for a, b in checks.items()}}
    last = c.index[-1]
    today = {"as_of_close": str(last.date()), "btc_idr_close": float(c[last]),
             "day_change": float(ret1[last]), "return_21d": float(mom21[last]),
             "fed_target_upper_known": float(s.at[last, "fed"]), "fed_change_180d_pp": float(s.at[last, "fed_chg180"]),
             "ust2y_known": float(s.at[last, "y2"]), "ust2y_change_90d_pp": float(s.at[last, "y2_chg90"]),
             "fear_greed": float(s.at[last, "fng"]),
             "rule_wants_long": {k: bool(v["entry"].reindex(c.index).fillna(False)[last]
                                         and not (v.get("close_exit") is not None and v["close_exit"][last]))
                                 for k, v in rules.items() if k != "BUYHOLD"}}
    out = {"period": [str(START.date()), str(last.date())], "n_trials": N_TRIALS, "rules": res, "verdict": verdict,
           "event_study": event_study(usd, fed_raw), "predict": predict_study(usd, sig), "today": today}
    Path(dest).write_text(json.dumps(out, indent=1, default=float))
    for k, v in res.items():
        a, pa, pb = v["all"], v["A_2018_22"], v["B_2023_26"]
        print(f"{k:22s} CAGR {a['cagr']:+7.1%} (A {pa['cagr']:+7.1%} B {pb['cagr']:+7.1%}) Sharpe {a['sharpe']:5.2f} "
              f"(A {pa['sharpe']:5.2f} B {pb['sharpe']:5.2f}) DD {a['max_dd']:6.1%} inv {a['invested_share']:4.0%} "
              f"trips/yr {a['round_trips_per_year']:6.1f} net/trip {a['mean_net_per_round_trip']:+6.2%} "
              f"win {a['win_rate']:4.0%} DSR {v.get('dsr_N111', float('nan')):.2f}")
    print(json.dumps(verdict))
    print(json.dumps(today, indent=1))


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2])
