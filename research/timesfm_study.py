"""Evaluate TimesFM 2.5 zero-shot forecasts vs the 21-day trend rule — see PREREGISTERED_timesfm.md.
Usage: python -I research/timesfm_study.py <data_dir> <forecasts_csv> <out_json>
<data_dir> holds <coin>_1d.json ([[date, close], ...]) written by timesfm_forecasts.py."""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import norm, spearmanr

COINS = ["btc", "eth", "sol", "xrp", "doge"]
START, END = pd.Timestamp("2021-01-01"), pd.Timestamp("2026-12-10")
P2_START, C_START = pd.Timestamp("2024-01-01"), pd.Timestamp("2025-09-16")
FEE_BUY, FEE_SELL = 0.002111, 0.004211
HALF_SPREAD = {"btc": 0.00015}
ENTER_C = 0.0075
N_TRIALS = 117
G = 0.5772156649
PERIODS = {"all": (START, None), "P1_2021_23": (START, P2_START), "P2_2024_26": (P2_START, None),
           "C_post_release": (C_START, None)}


def load(data, csv_path):
    fc = pd.read_csv(csv_path, parse_dates=["date"])
    out = {}
    for c in COINS:
        rows = json.loads((data / f"{c}_1d.json").read_text())
        close = pd.Series({pd.Timestamp(d): v for d, v in rows}).sort_index()
        df = pd.DataFrame({"close": close})
        df["ret"] = close.pct_change()
        df["mom21"] = close / close.shift(21) - 1
        df["rv60"] = np.log(close).diff().rolling(60).std()
        for h in (1, 7):
            df[f"f{h}"] = close.shift(-h) / close - 1
            df[f"c{h}"] = close.shift(-h)
        f = fc[fc["coin"] == c].set_index("date").sort_index()
        if not np.allclose(f["close"], close.reindex(f.index)):
            raise SystemExit(f"{c}: forecast file and candle file disagree")
        for h in (1, 7):
            df[f"r{h}"] = f[f"p{h}"] / f["close"] - 1
            df[f"p{h}"] = f[f"p{h}"]
            df[f"q10_{h}"], df[f"q90_{h}"] = f[f"q10_{h}"], f[f"q90_{h}"]
        df["elig"] = df["r1"].notna()
        out[c] = df[(df.index >= START) & (df.index <= END)]
    return out


def hysteresis(r, enter, stay):
    pos, held = np.zeros(len(r)), 0
    for i, v in enumerate(r.to_numpy()):
        if np.isnan(v):
            held = 0
        elif held == 0 and v > enter:
            held = 1
        elif held == 1 and not v > stay:
            held = 0
        pos[i] = held
    return pd.Series(pos, index=r.index)


def signals(df):
    e = df["elig"]
    return {"BUYHOLD": e.astype(float),
            "T21": ((df["mom21"] > 0) & e).astype(float),
            "TF1": ((df["r1"] > 0) & e).astype(float),
            "TF7": ((df["r7"] > 0) & e).astype(float),
            "TF7C": hysteresis(df["r7"], ENTER_C, 0.0),
            "TF7+T21": ((df["r7"] > 0) & (df["mom21"] > 0) & e).astype(float)}


def sleeve(df, pos, coin):
    """Daily net returns of one long/flat sleeve; position decided at each close."""
    hs = HALF_SPREAD.get(coin, 0.0006)
    p = pos.to_numpy()
    ret = df["ret"].fillna(0.0).to_numpy()
    net, trips, prev, eq_entry, eq = np.zeros(len(p)), [], 0.0, 1.0, 1.0
    for i in range(len(p)):
        g = prev * ret[i]                      # held from yesterday's close
        cost = 0.0
        if p[i] > prev:
            cost = FEE_BUY + hs
        elif p[i] < prev:
            cost = FEE_SELL + hs
        net[i] = (1 + g) * (1 - cost) - 1
        if p[i] > prev:
            eq_entry = eq * (1 + g)            # equity just before paying the buy cost
        eq *= 1 + net[i]
        if p[i] < prev:
            trips.append((df.index[i], eq / eq_entry - 1))
        prev = p[i]
    return pd.Series(net, index=df.index), trips


def perf(r, pos_share, trips, a, b):
    m = r.index >= a
    if b is not None:
        m &= r.index < b
    x = r[m]
    t = [v for d, v in trips if d >= a and (b is None or d < b)]
    years = len(x) / 365.25
    eq = (1 + x).cumprod()
    return {"cagr": float(eq.iloc[-1] ** (1 / years) - 1), "total_return": float(eq.iloc[-1] - 1),
            "sharpe": float(x.mean() / x.std() * np.sqrt(365)) if x.std() > 0 else 0.0,
            "max_dd": float((eq / eq.cummax() - 1).min()), "invested_share": float(pos_share[m].mean()),
            "round_trips_per_coin_year": float(len(t) / len(COINS) / years),
            "mean_net_per_round_trip": float(np.mean(t)) if t else 0.0,
            "win_rate": float(np.mean(np.array(t) > 0)) if t else 0.0}


def quality(dfs, h, a, b):
    parts = []
    for c, df in dfs.items():
        m = df["elig"] & df[f"f{h}"].notna() & (df.index >= a)
        if b is not None:
            m &= df.index < b
        d = df.loc[m, [f"r{h}", f"f{h}", f"p{h}", f"c{h}", "close", f"q10_{h}", f"q90_{h}"]].copy()
        d.columns = ["r", "f", "p", "c", "close", "q10", "q90"]
        parts.append(d)
    d = pd.concat(parts)
    monthly = np.array([spearmanr(g["r"], g["f"]).statistic for _, g in d.groupby(d.index.to_period("M"))
                        if len(g) >= 30])
    return {"n": int(len(d)), "ic_pooled": float(spearmanr(d["r"], d["f"]).statistic),
            "ic_monthly_mean": float(monthly.mean()),
            "ic_monthly_t": float(monthly.mean() / (monthly.std(ddof=1) / np.sqrt(len(monthly)))),
            "months": int(len(monthly)),
            "direction_hit_rate": float((np.sign(d["r"]) == np.sign(d["f"])).mean()),
            "share_predicted_up": float((d["r"] > 0).mean()), "share_actual_up": float((d["f"] > 0).mean()),
            "median_abs_predicted": float(d["r"].abs().median()), "median_abs_actual": float(d["f"].abs().median()),
            "mae_vs_no_change": float((d["p"] / d["close"] - d["c"] / d["close"]).abs().mean() / d["f"].abs().mean()),
            "coverage_10_90": float(((d["c"] >= d["q10"]) & (d["c"] <= d["q90"])).mean())}


def vol_check(dfs, a, b):
    parts = []
    for df in dfs.values():
        m = df["elig"] & df["f7"].notna() & df["rv60"].notna() & (df.index >= a)
        if b is not None:
            m &= df.index < b
        parts.append(pd.DataFrame({"width": (df["q90_7"] - df["q10_7"]) / df["close"], "rv60": df["rv60"],
                                   "abs7": df["f7"].abs()})[m])
    d = pd.concat(parts).iloc[::7]  # thin overlapping 7-day windows
    return {"n": int(len(d)), "rank_corr_interval_width": float(spearmanr(d["width"], d["abs7"]).statistic),
            "rank_corr_rv60": float(spearmanr(d["rv60"], d["abs7"]).statistic)}


def main(data, csv_path, dest):
    dfs = load(data, csv_path)
    idx = pd.date_range(START, END, freq="D")
    names = ["BUYHOLD", "T21", "TF1", "TF7", "TF7C", "TF7+T21"]
    port, share, trips = {}, {}, {n: [] for n in names}
    sig = {c: signals(df) for c, df in dfs.items()}
    for n in names:
        cols, pcols = [], []
        for c, df in dfs.items():
            r, t = sleeve(df, sig[c][n], c)
            cols.append(r.reindex(idx).fillna(0.0))
            pcols.append(sig[c][n].reindex(idx).fillna(0.0))
            trips[n] += t
        port[n] = pd.concat(cols, axis=1).mean(axis=1)
        share[n] = pd.concat(pcols, axis=1).mean(axis=1)
    res = {n: {p: perf(port[n], share[n], trips[n], a, b) for p, (a, b) in PERIODS.items()} for n in names}
    qual = {f"h{h}": {p: quality(dfs, h, a, b) for p, (a, b) in PERIODS.items()} for h in (1, 7)}
    trials = ["TF1", "TF7", "TF7C", "TF7+T21"]
    sr = {k: port[k].mean() / port[k].std() for k in trials}
    sr0 = np.std(list(sr.values()), ddof=1) * ((1 - G) * norm.ppf(1 - 1 / N_TRIALS)
                                               + G * norm.ppf(1 - 1 / (N_TRIALS * np.e)))
    verdict = {}
    for k in trials:
        d = port[k]
        res[k]["dsr_N117"] = float(norm.cdf((sr[k] - sr0) * np.sqrt(len(d) - 1)
                                            / np.sqrt(1 - d.skew() * sr[k] + (d.kurt() + 2) / 4 * sr[k] ** 2)))
        q = qual["h1" if k == "TF1" else "h7"]["all"]
        checks = {"net_CAGR>0_P1_and_P2": res[k]["P1_2021_23"]["cagr"] > 0 and res[k]["P2_2024_26"]["cagr"] > 0,
                  "Sharpe>=T21+0.10_full": res[k]["all"]["sharpe"] >= res["T21"]["all"]["sharpe"] + 0.10,
                  "Sharpe>=T21_period_C": res[k]["C_post_release"]["sharpe"] >= res["T21"]["C_post_release"]["sharpe"],
                  "monthly_IC>0_t>=2": q["ic_monthly_mean"] > 0 and q["ic_monthly_t"] >= 2,
                  "DSR>=0.95": res[k]["dsr_N117"] >= 0.95}
        verdict[k] = {"shadow_candidate": bool(all(checks.values())), "checks": {a: bool(b) for a, b in checks.items()}}
    verdict["timesfm_adds_to_trend_rule"] = bool(verdict["TF7+T21"]["checks"]["Sharpe>=T21+0.10_full"]
                                                 and verdict["TF7+T21"]["checks"]["Sharpe>=T21_period_C"])
    agree = float(np.mean([(sig[c]["TF7"][dfs[c]["elig"]] == sig[c]["T21"][dfs[c]["elig"]]).mean() for c in COINS]))
    last = {c: {"date": str(df.index[-1].date()), "pred_1d": float(df["r1"].iloc[-1]),
                "pred_7d": float(df["r7"].iloc[-1]), "return_21d": float(df["mom21"].iloc[-1]),
                "interval_7d": [float(df["q10_7"].iloc[-1] / df["close"].iloc[-1] - 1),
                                float(df["q90_7"].iloc[-1] / df["close"].iloc[-1] - 1)]} for c, df in dfs.items()}
    out = {"period": [str(START.date()), str(END.date())], "n_forecasts": int(sum(d["elig"].sum() for d in dfs.values())),
           "n_trials": N_TRIALS, "rules": res, "forecast_quality": qual,
           "volatility_check": {p: vol_check(dfs, a, b) for p, (a, b) in PERIODS.items()},
           "tf7_t21_same_position_share": agree, "verdict": verdict, "latest_forecasts": last}
    Path(dest).write_text(json.dumps(out, indent=1, default=float))
    for n in names:
        row = res[n]
        print(f"{n:8s} " + " | ".join(f"{p[:2]} {row[p]['cagr']:+6.1%} S {row[p]['sharpe']:5.2f} DD {row[p]['max_dd']:5.0%}"
                                      for p in PERIODS) +
              f" | inv {row['all']['invested_share']:.0%} trips/coin/yr {row['all']['round_trips_per_coin_year']:.0f} "
              f"net/trip {row['all']['mean_net_per_round_trip']:+.2%} win {row['all']['win_rate']:.0%} "
              f"DSR {row.get('dsr_N117', float('nan')):.2f}")
    print(json.dumps({k: {p: {a: round(b, 4) for a, b in v.items()} for p, v in q.items()} for k, q in qual.items()}, indent=1))
    print(json.dumps(out["volatility_check"]), "agree", round(agree, 3))
    print(json.dumps(verdict))
    print(json.dumps(last, indent=1))


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2], sys.argv[3])
