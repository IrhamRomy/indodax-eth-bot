"""Intraday ML study with bid/offer and volume features — see PREREGISTERED_intraday_ml.md.

Usage: python -I research/intraday_ml_study.py <data_dir> <cost_hurdle_json> <out_json>
<data_dir> holds {coin}_60.json (Indodax, fetch_intraday_data.py) and bn_{coin}_60.json
(Binance, fetch_binance_1h.py). <cost_hurdle_json> = output of intraday_cost_hurdle_study.py
(its 17 rule Sharpes enter the deflated-Sharpe trial set).
"""
import json
import sys
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd
from scipy.stats import norm, spearmanr

COINS = ["btc", "eth", "sol", "xrp", "doge"]
FEES = {"maker": (0.001111, 0.003211), "taker": (0.002111, 0.004211)}
ENTER = 0.00432
OOS_START = pd.Timestamp("2024-01-01", tz="UTC")
SPLIT = pd.Timestamp("2025-01-01", tz="UTC")
PARAMS = dict(objective="regression", num_leaves=15, learning_rate=0.03, min_data_in_leaf=500,
              feature_fraction=0.8, bagging_fraction=0.8, bagging_freq=1, lambda_l2=1.0,
              seed=7, deterministic=True, num_threads=4, verbose=-1)
N_TREES = 300
P_COLS = ["r1", "r4", "r24", "r168", "rv24", "rv168", "rng24", "btc_r1", "btc_r24", "hour", "dow", "coin"]
B_COLS = ["ar_spread24", "ar_spread168", "imb1", "imb4", "imb24"]
V_COLS = ["vol1_rel", "vol24_rel", "zero24", "bn_vol1_rel", "bn_trades1_rel"]
N_TRIALS = 95


def load(data, coin):
    ix = json.loads((data / f"{coin}_60.json").read_text())
    df = pd.DataFrame([[t] + v for t, v in ix], columns=["t", "o", "h", "l", "c", "v"])
    bn = pd.DataFrame(json.loads((data / f"bn_{coin}_60.json").read_text()),
                      columns=["t", "bn_c", "bn_v", "bn_tb", "bn_n"])
    df = df.merge(bn, on="t", how="left")
    df["time"] = pd.to_datetime(df["t"], unit="s", utc=True)
    return df.set_index("time").sort_index()


def features(df, btc):
    f = pd.DataFrame(index=df.index)
    lc, lh, ll = np.log(df["c"]), np.log(df["h"]), np.log(df["l"])
    r1 = lc.diff()
    for k in (1, 4, 24, 168):
        f[f"r{k}"] = lc.diff(k)
    f["rv24"], f["rv168"] = r1.rolling(24).std(), r1.rolling(168).std()
    hi, lo = df["h"].rolling(24).max(), df["l"].rolling(24).min()
    f["rng24"] = ((df["c"] - lo) / (hi - lo)).where(hi > lo, 0.5)
    blc = np.log(btc["c"]).reindex(df.index)
    f["btc_r1"], f["btc_r24"] = blc.diff(), blc.diff(24)
    f["hour"], f["dow"] = df.index.hour, df.index.dayofweek
    # bid/offer: Abdi-Ranaldo (2017); product for bar i needs eta[i+1] -> known one bar later
    eta = (lh + ll) / 2
    prod = ((lc - eta) * (lc - eta.shift(-1))).shift(1)
    for w in (24, 168):
        f[f"ar_spread{w}"] = np.sqrt((4 * prod.rolling(w).mean()).clip(lower=0))
    tb, bv = df["bn_tb"], df["bn_v"]
    for w in (1, 4, 24):
        s_tb, s_v = tb.rolling(w).sum(), bv.rolling(w).sum()
        f[f"imb{w}"] = (2 * s_tb / s_v - 1).where(s_v > 0, 0.0)
    # volume
    vidr = df["v"] * df["c"]
    f["vol1_rel"] = np.log((vidr + 1) / (vidr.shift(1).rolling(168).median() + 1))
    f["vol24_rel"] = np.log((vidr.rolling(24).sum() + 1) / (vidr.shift(24).rolling(168).sum() / 7 + 1))
    f["zero24"] = (df["v"] == 0).astype(float).rolling(24).mean()
    f["bn_vol1_rel"] = np.log((bv + 1e-9) / (bv.shift(1).rolling(168).median() + 1e-9))
    f["bn_trades1_rel"] = np.log((df["bn_n"] + 1) / (df["bn_n"].shift(1).rolling(168).median() + 1))
    return f


def build(data):
    raw = {c: load(data, c) for c in COINS}
    frames = []
    for i, c in enumerate(COINS):
        f = features(raw[c], raw["btc"])
        f["coin"] = i
        lc = np.log(raw[c]["c"])
        for H in (4, 24):
            f[f"y{H}"] = lc.shift(-H) - lc
        f["c"], f["sym"] = raw[c]["c"], c
        frames.append(f.iloc[168:])
    return pd.concat(frames).sort_index(), raw


def walk_forward(X, H, cols):
    """Monthly retrain; returns OOS predictions (Series aligned to X) and the monthly models."""
    pred = pd.Series(np.nan, index=range(len(X)))
    months = pd.date_range(OOS_START, X.index.max(), freq="MS", tz="UTC")
    models = {}
    ycol = f"y{H}"
    t = X.index
    for m in months:
        m_end = m + pd.offsets.MonthBegin(1)
        cut = m - pd.Timedelta(hours=H + 24)
        tr = (t <= cut) & X[ycol].notna().values & X[cols].notna().all(axis=1).values  # target ends >= 24h before m
        te = (t >= m) & (t < m_end)
        ds = lgb.Dataset(X.loc[tr, cols], X.loc[tr, ycol], categorical_feature=["coin"], free_raw_data=False)
        mdl = lgb.train(PARAMS, ds, num_boost_round=N_TREES)
        idx = np.where(te)[0]
        pred.iloc[idx] = mdl.predict(X.iloc[idx][cols])
        models[m] = (mdl, idx)
    return pred.values, models


def ic_stats(X, p, H, period):
    ycol = f"y{H}"
    m = ~np.isnan(p) & X[ycol].notna().values & period
    pooled = spearmanr(p[m], X[ycol].values[m]).statistic
    monthly = []
    for _, g in pd.DataFrame({"p": p[m], "y": X[ycol].values[m]}, index=X.index[m]).groupby(
            X.index[m].to_period("M")):
        if len(g) > 50:
            monthly.append(spearmanr(g["p"], g["y"]).statistic)
    monthly = np.array(monthly)
    t = monthly.mean() / (monthly.std(ddof=1) / np.sqrt(len(monthly))) if len(monthly) > 2 else np.nan
    return {"ic_pooled": float(pooled), "ic_monthly_mean": float(monthly.mean()),
            "ic_monthly_t": float(t), "months": int(len(monthly))}


def trade(X, p, H, raw):
    """Long/flat per coin on an H-hour grid; returns hourly portfolio returns per cost mode + trade stats."""
    out = {}
    X = X.assign(p=p)
    hours = None
    per_mode = {m: [] for m in ("gross", "maker", "taker")}
    trips_list, trip_gross = [], []
    for c in COINS:
        sub = X[X["sym"] == c]
        sub = sub[sub.index >= OOS_START]
        close = raw[c]["c"].loc[sub.index.min():]
        hr = close.pct_change().fillna(0.0)
        spread = sub["ar_spread168"].reindex(close.index).ffill().fillna(0.0)
        grid = sub.index[(sub.index.hour % H == 0)]
        dec = pd.Series(np.nan, index=close.index)
        cost = {m: pd.Series(0.0, index=close.index) for m in ("maker", "taker")}
        held, entry_px = 0, None
        for g in grid:
            pv = sub.at[g, "p"]
            if np.isnan(pv):
                continue
            new = 1 if (held == 0 and pv > ENTER) or (held == 1 and pv > 0) else 0
            if new != held:
                fb, fs = FEES["maker"]
                tb_, ts_ = FEES["taker"]
                half = spread.at[g] / 2
                if new == 1:
                    cost["maker"].at[g] += fb
                    cost["taker"].at[g] += tb_ + half
                    entry_px = close.at[g]
                else:
                    cost["maker"].at[g] += fs
                    cost["taker"].at[g] += ts_ + half
                    trip_gross.append(close.at[g] / entry_px - 1)
                    trips_list.append(c)
                held = new
            dec.at[g] = held
        pos = dec.ffill().fillna(0.0)  # position held from each decision close until the next one
        held_ret = pos.shift(1).fillna(0.0) * hr  # earn bar j return if held at close j-1
        per_mode["gross"].append(held_ret)
        for m in ("maker", "taker"):
            per_mode[m].append(held_ret - cost[m])
        hours = close.index if hours is None else hours.intersection(close.index)
    port = {m: pd.concat(v, axis=1).reindex(hours).fillna(0.0).mean(axis=1) for m, v in per_mode.items()}
    years = len(hours) / 8760
    out["round_trips_per_coin_yr"] = len(trips_list) / len(COINS) / years
    out["gross_per_round_trip"] = float(np.mean(trip_gross)) if trip_gross else 0.0
    out["share_round_trips_gross_positive"] = float(np.mean(np.array(trip_gross) > 0)) if trip_gross else 0.0
    out["share_round_trips_beat_taker_cost"] = float(np.mean(np.array(trip_gross) > 0.0063)) if trip_gross else 0.0
    return port, out


def perf(r):
    if len(r) == 0:
        return {}
    eq = (1 + r).cumprod()
    years = len(r) / 8760
    return {"cagr": float(eq.iloc[-1] ** (1 / years) - 1) if eq.iloc[-1] > 0 else -1.0,
            "sharpe": float(r.mean() / r.std() * np.sqrt(8760)) if r.std() > 0 else 0.0,
            "max_dd": float((eq / eq.cummax() - 1).min()), "invested_hours_share": float((r != 0).mean())}


def dsr(r, trial_sr_hourly):
    g = 0.5772156649
    sr, t = r.mean() / r.std(), len(r)
    sr0 = np.sqrt(np.var(trial_sr_hourly, ddof=1)) * ((1 - g) * norm.ppf(1 - 1 / N_TRIALS)
                                                        + g * norm.ppf(1 - 1 / (N_TRIALS * np.e)))
    return float(norm.cdf((sr - sr0) * np.sqrt(t - 1) / np.sqrt(1 - r.skew() * sr + (r.kurt() + 2) / 4 * sr ** 2)))


def main(data, hurdle_path, dest):
    X, raw = build(data)
    early = (X.index >= OOS_START) & (X.index < SPLIT)
    late = X.index >= SPLIT
    allp = X.index >= OOS_START
    res, ports = {}, {}
    rng = np.random.default_rng(7)
    for H in (4, 24):
        for name, cols in (("M_full", P_COLS + B_COLS + V_COLS), ("M_price", P_COLS)):
            key = f"{name}_H{H}"
            p, models = walk_forward(X, H, cols)
            r = {"ic": {k: ic_stats(X, p, H, msk) for k, msk in (("all", allp), ("2024", early), ("2025_26", late))}}
            port, tstats = trade(X, p, H, raw)
            ports[key] = port
            r["trades"] = tstats
            r["perf"] = {per: {m: perf(port[m][(port[m].index >= a) & (port[m].index < b)])
                               for m in ("gross", "maker", "taker")}
                         for per, (a, b) in {"all": (OOS_START, X.index.max() + pd.Timedelta(hours=1)),
                                             "2024": (OOS_START, SPLIT),
                                             "2025_26": (SPLIT, X.index.max() + pd.Timedelta(hours=1))}.items()}
            gain = pd.Series(0.0, index=cols)
            for mdl, _ in models.values():
                gain += pd.Series(mdl.feature_importance("gain"), index=cols)
            r["gain_share"] = (gain / gain.sum()).sort_values(ascending=False).round(4).to_dict()
            if name == "M_full":
                perm = {}
                for blk, bcols in (("bid_offer", B_COLS), ("volume", V_COLS)):
                    p2 = p.copy()
                    for mdl, idx in models.values():
                        Xm = X.iloc[idx][cols].copy()
                        order = rng.permutation(len(Xm))
                        Xm[bcols] = Xm[bcols].values[order]
                        p2[idx] = mdl.predict(Xm)
                    perm[blk] = {k: r["ic"][k]["ic_pooled"] - ic_stats(X, p2, H, msk)["ic_pooled"]
                                 for k, msk in (("all", allp), ("2024", early), ("2025_26", late))}
                r["permutation_ic_drop"] = perm
            res[key] = r
            print(key, json.dumps({"ic": r["ic"]["all"], "trades": tstats,
                                   "taker_2024": r["perf"]["2024"]["taker"], "taker_2025_26": r["perf"]["2025_26"]["taker"]}),
                  flush=True)
    # deflated Sharpe with today's 21 intraday trials (17 cost-hurdle rules + 4 models)
    hurdle = json.loads(Path(hurdle_path).read_text())
    trial = []
    for tf, bpy in (("tf_60", 8760), ("tf_15", 35040)):
        for rule, per in hurdle[tf]["rules"].items():
            if rule != "buyhold":
                trial.append(per["all"]["taker"]["sharpe"] / np.sqrt(8760))
    for k in res:
        trial.append(res[k]["perf"]["all"]["taker"]["sharpe"] / np.sqrt(8760))
    for k in res:
        rr = ports[k]["taker"]
        res[k]["dsr_taker_N95"] = dsr(rr[rr.index >= OOS_START], np.array(trial))
    # decision
    verdict = {}
    for k, r in res.items():
        checks = {"taker_CAGR>0_2024": r["perf"]["2024"]["taker"]["cagr"] > 0,
                  "taker_CAGR>0_2025_26": r["perf"]["2025_26"]["taker"]["cagr"] > 0,
                  "monthly_IC>0_t>=2": r["ic"]["all"]["ic_monthly_mean"] > 0 and r["ic"]["all"]["ic_monthly_t"] >= 2,
                  "DSR>=0.95": r["dsr_taker_N95"] >= 0.95}
        verdict[k] = {"useful": all(checks.values()), "checks": checks}
    for H in (4, 24):
        f, pr = res[f"M_full_H{H}"]["ic"], res[f"M_price_H{H}"]["ic"]
        verdict[f"bid_offer_volume_add_value_H{H}"] = all(
            f[p]["ic_pooled"] - pr[p]["ic_pooled"] >= 0.01 for p in ("2024", "2025_26"))
    out = {"oos": [str(OOS_START), str(X.index.max())], "n_trials": N_TRIALS, "n_trial_sharpes_for_variance": len(trial),
           "results": res, "verdict": verdict}
    Path(dest).write_text(json.dumps(out, indent=1, default=float))
    print(json.dumps(verdict, indent=1))


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2], sys.argv[3])
