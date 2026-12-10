"""Top-gainer intraday study — see PREREGISTERED_gainers_intraday.md.
Usage: python -I research/gainers_intraday_study.py <data_dir> <out_json>"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import norm

MIN_VOL24 = 3e8
TOP_N = 5
FEE_BUY = {"taker": 0.002111, "maker": 0.001111}
FEE_SELL = {"taker": 0.004211, "maker": 0.003211}
SPREAD_FLOOR = 0.0025
H1_END = pd.Timestamp("2026-06-01", tz="UTC")
N_TRIALS = 101


def load(data):
    closes, vols, spreads = {}, {}, {}
    for f in sorted(data.glob("*.json")):
        if f.name == "pairs.json":
            continue
        rows = json.loads(f.read_text())
        if len(rows) < 200:
            continue
        a = np.array(rows, dtype=float)
        idx = pd.to_datetime(a[:, 0].astype(np.int64), unit="s", utc=True)
        h, lo, c, v = (pd.Series(a[:, k], index=idx) for k in (2, 3, 4, 5))
        closes[f.stem], vols[f.stem] = c, v * c
        lc, eta = np.log(c), (np.log(h) + np.log(lo)) / 2
        prod = ((lc - eta) * (lc - eta.shift(-1))).shift(1)  # known one bar later
        spreads[f.stem] = np.sqrt((4 * prod.rolling(168, min_periods=48).mean()).clip(lower=0))
    grid = pd.date_range(min(s.index.min() for s in closes.values()),
                         max(s.index.max() for s in closes.values()), freq="h")
    first = pd.Series({k: s.index.min() for k, s in closes.items()})
    C = pd.DataFrame(closes).reindex(grid).ffill()
    V = pd.DataFrame(vols).reindex(grid).fillna(0.0)
    S = pd.DataFrame(spreads).reindex(grid).ffill().fillna(0.0).clip(lower=SPREAD_FLOOR)
    old_enough = pd.DataFrame({k: grid >= t + pd.Timedelta(hours=168) for k, t in first.items()}, index=grid)
    liquid = (V.rolling(24).sum() >= MIN_VOL24) & old_enough
    return C, V, S, liquid


def simulate(C, S, liquid, sig_h, H, mode):
    sig = C / C.shift(sig_h) - 1
    R = C.pct_change().fillna(0.0)
    start = liquid.index[0] + pd.Timedelta(hours=192)
    grid = [t for t in liquid.index[liquid.index >= start] if t.hour % H == 0]
    wg = pd.DataFrame(0.0, index=pd.DatetimeIndex(grid), columns=C.columns)
    cost = pd.Series(0.0, index=C.index)
    held, entry, positions = set(), {}, []
    for g in grid:
        s = sig.loc[g].where(liquid.loc[g] & (sig.loc[g] > 0)).dropna()
        new = set(s.nlargest(TOP_N).index)
        for coin in held - new:
            sc = FEE_SELL[mode] + (S.at[g, coin] / 2 if mode == "taker" else 0.0)
            cost.at[g] += sc / TOP_N
            e_t, e_cost = entry.pop(coin)
            gross = C.at[g, coin] / C.at[e_t, coin] - 1
            positions.append((e_t, g, coin, gross, gross - e_cost - sc))
        for coin in new - held:
            bc = FEE_BUY[mode] + (S.at[g, coin] / 2 if mode == "taker" else 0.0)
            cost.at[g] += bc / TOP_N
            entry[coin] = (g, bc)
        held = new
        if held:
            wg.loc[g, list(held)] = 1.0 / TOP_N
    w = wg.reindex(C.index).ffill().fillna(0.0)  # weights held from each grid close to the next
    port = (w.shift(1).fillna(0.0) * R).sum(axis=1) - cost
    port = port[port.index >= start]
    pos = pd.DataFrame(positions, columns=["entry", "exit", "coin", "gross", "net"])
    return port, pos


def stats(port, pos, a=None, b=None):
    p = port[(port.index >= a) if a is not None else slice(None)] if a is not None else port
    if b is not None:
        p = p[p.index < b]
    q = pos
    if a is not None:
        q = q[q["entry"] >= a]
    if b is not None:
        q = q[q["entry"] < b]
    daily = (1 + p).groupby(p.index.floor("D")).prod() - 1
    years = len(p) / 8760
    eq = float((1 + p).prod())
    return {"cagr": eq ** (1 / years) - 1 if eq > 0 else -1.0,
            "sharpe_daily_ann": float(daily.mean() / daily.std() * np.sqrt(365)) if daily.std() > 0 else 0.0,
            "t_stat_daily": float(daily.mean() / daily.std() * np.sqrt(len(daily))) if daily.std() > 0 else 0.0,
            "max_dd": float(((1 + p).cumprod() / (1 + p).cumprod().cummax() - 1).min()),
            "positions": int(len(q)), "positions_per_day": float(len(q) / max(len(daily), 1)),
            "mean_gross_per_position": float(q["gross"].mean()) if len(q) else 0.0,
            "mean_net_per_position": float(q["net"].mean()) if len(q) else 0.0,
            "median_net_per_position": float(q["net"].median()) if len(q) else 0.0,
            "p95_net_per_position": float(q["net"].quantile(0.95)) if len(q) else 0.0,
            "hit_rate_net": float((q["net"] > 0).mean()) if len(q) else 0.0}, daily


def event_study(C, liquid, sig_h):
    sig = C / C.shift(sig_h) - 1
    out = {}
    for h in (1, 4, 24):
        fwd = C.shift(-h) / C - 1
        univ = fwd.where(liquid).mean(axis=1)
        rows = []
        for t in sig.index[200:-h]:
            s = sig.loc[t].where(liquid.loc[t] & (sig.loc[t] > 0)).dropna().nlargest(TOP_N)
            for coin, g in s.items():
                f = fwd.at[t, coin]
                if np.isfinite(f):
                    rows.append((g, f, f - univ.at[t]))
        e = pd.DataFrame(rows, columns=["gain", "fwd", "excess"])
        res = {"n": len(e), "mean_fwd": e["fwd"].mean(), "median_fwd": e["fwd"].median(),
               "mean_excess": e["excess"].mean(), "share_up": (e["fwd"] > 0).mean()}
        for lo, hi in ((0.0, 0.1), (0.1, 0.2), (0.2, 0.5), (0.5, 99)):
            m = (e["gain"] >= lo) & (e["gain"] < hi)
            res[f"gain_{lo:.0%}_{hi:.0%}"] = {"n": int(m.sum()), "mean_fwd": e.loc[m, "fwd"].mean(),
                                               "median_fwd": e.loc[m, "fwd"].median()}
        out[f"{h}h"] = res
    return out


def main(data, dest):
    C, V, S, liquid = load(data)
    res, daily_sr = {}, {}
    dailies = {}
    for sig_h in (24, 1):
        for H in (1, 4, 24):
            key = f"S{sig_h}_H{H}"
            res[key] = {}
            for mode in ("taker", "maker"):
                port, pos = simulate(C, S, liquid, sig_h, H, mode)
                full, daily = stats(port, pos)
                res[key][mode] = {"all": full, "H1": stats(port, pos, None, H1_END)[0],
                                  "H2": stats(port, pos, H1_END, None)[0]}
                if mode == "taker":
                    dailies[key] = daily
                    daily_sr[key] = daily.mean() / daily.std()
            print(key, json.dumps({m: {k: round(v, 4) for k, v in res[key][m]["all"].items()} for m in res[key]}),
                  flush=True)
    g = 0.5772156649
    sr0 = np.std(list(daily_sr.values()), ddof=1) * ((1 - g) * norm.ppf(1 - 1 / N_TRIALS)
                                                      + g * norm.ppf(1 - 1 / (N_TRIALS * np.e)))
    for key, d in dailies.items():
        sr = d.mean() / d.std()
        res[key]["dsr_N101"] = float(norm.cdf((sr - sr0) * np.sqrt(len(d) - 1)
                                              / np.sqrt(1 - d.skew() * sr + (d.kurt() + 2) / 4 * sr ** 2)))
        t = res[key]["taker"]
        res[key]["worth_trading"] = bool(t["H1"]["cagr"] > 0 and t["H2"]["cagr"] > 0
                                         and t["all"]["t_stat_daily"] >= 2 and res[key]["dsr_N101"] >= 0.95)
    ev = {f"S{s}": event_study(C, liquid, s) for s in (24, 1)}
    liq_count = liquid.sum(axis=1)
    out = {"period": [str(C.index[0]), str(C.index[-1])], "pairs_loaded": int(C.shape[1]),
           "liquid_pairs_per_hour_median": float(liq_count[liq_count.index >= C.index[0] + pd.Timedelta(hours=192)].median()),
           "strategies": res, "event_study": ev}
    Path(dest).write_text(json.dumps(out, indent=1, default=float))
    print(json.dumps({k: {"worth": v["worth_trading"], "dsr": round(v["dsr_N101"], 3)} for k, v in res.items()}))
    print(json.dumps(ev, indent=1, default=lambda x: round(float(x), 4)))


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2])
