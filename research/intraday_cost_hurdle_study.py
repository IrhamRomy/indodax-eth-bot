"""Intraday cost-hurdle study on Indodax IDR candles, with bid/offer and volume (descriptive).

Question: can any simple intraday rule on BTC ETH SOL XRP DOGE earn more per round trip
than it costs on Indodax, once fees, tax, the bid/offer spread and fills are modelled?

Data   research/fetch_intraday_data.py: 1h bars 2023-01 -> 2026-11-30, 15m bars 2024-01 -> 2026-11-30,
       plus live best bid/offer snapshots (quotes.json) to check the spread estimate.
Bid/offer  Indodax keeps no quote history, so the spread of every bar is estimated from close, high
       and low with Abdi & Ranaldo (2017, Review of Financial Studies 30(12) 4437-4480):
       s^2 = 4 E[(c_t - eta_t)(c_t - eta_t+1)], eta = (log high + log low)/2, mean over the previous
       7 days of bars, negatives set to 0. Only past bars are used (no look-ahead).
Volume IDR volume per bar = coin volume x close. "_vol" variants only ENTER when the signal bar's
       IDR volume is above the median of the previous 7 days of bars (exits are never blocked).
Execution (long/flat, 20% per coin, signal from bars closed at t):
  mid    trade at the close, no costs (upper bound)
  taker  market orders: pay half the estimated spread + buy 0.2111% / sell 0.4211%
         (0.20% fee + 0.0111% CFX, + 0.21% PPh 22 on sells)
  maker  limit at bid (buy) / offer (sell) = close -/+ half spread, valid for the next bar only,
         filled only if that bar trades THROUGH the limit; fees buy 0.1111% / sell 0.3211%.
         Unfilled orders are re-placed at the next close while the signal still wants the change.
Usage: python -I research/intraday_cost_hurdle_study.py <data_dir> <out_json>
"""
import json
import math
import sys
from pathlib import Path
from statistics import median

COINS = ["btc", "eth", "sol", "xrp", "doge"]
FEES = {"taker": (0.002111, 0.004211), "maker": (0.001111, 0.003211)}
SPLIT = 1735689600  # 2025-01-01 UTC
RULES = {"60": ["buyhold", "tsmom_504", "tsmom_24", "tsmom_6", "reversal_1", "donchian_24_12",
                "tsmom_24_vol", "tsmom_6_vol", "reversal_1_vol", "donchian_24_12_vol"],
         "15": ["buyhold", "tsmom_16", "tsmom_96", "reversal_1", "donchian_96_48",
                "tsmom_16_vol", "tsmom_96_vol", "reversal_1_vol", "donchian_96_48_vol"]}
BPD = {"60": 24, "15": 96}


def load(data, coin, tf):
    rows = json.loads((data / f"{coin}_{tf}.json").read_text())
    t = [r[0] for r in rows]
    o, h, lo, c, v = (list(x) for x in zip(*[r[1] for r in rows]))
    return t, h, lo, c, [vv * cc for vv, cc in zip(v, c)]


def ar_spread(h, lo, c, window):
    """Abdi-Ranaldo spread known at the close of bar i (uses products up to bar i-1/i)."""
    n = len(c)
    eta = [(math.log(h[i]) + math.log(lo[i])) / 2 for i in range(n)]
    lc = [math.log(x) for x in c]
    prod = [0.0] * n                       # prod[i] needs eta[i+1] -> known at close of i+1
    for i in range(n - 1):
        prod[i] = (lc[i] - eta[i]) * (lc[i] - eta[i + 1])
    s, run = [0.0] * n, 0.0
    for i in range(n):
        if i >= 1:
            run += prod[i - 1]
        if i - 1 - window >= 0:
            run -= prod[i - 1 - window]
        k = min(i, window)
        s[i] = math.sqrt(max(0.0, 4 * run / k)) if k > 0 else 0.0
    return s


def vol_ok(vidr, window):
    """True when bar volume > median volume of the previous `window` bars (sampled every 6 bars for speed)."""
    out = [False] * len(vidr)
    for i in range(window, len(vidr)):
        past = vidr[i - window:i:6]
        out[i] = vidr[i] > median(past)
    return out


def desired(rule, h, lo, c, vok):
    n = len(c)
    base = rule[:-4] if rule.endswith("_vol") else rule
    d = [0.0] * n
    if base == "buyhold":
        d = [1.0] * n
    elif base.startswith("tsmom"):
        k = int(base.split("_")[1])
        for i in range(k, n):
            d[i] = 1.0 if c[i] > c[i - k] else 0.0
    elif base.startswith("reversal"):
        for i in range(1, n):
            d[i] = 1.0 if c[i] < c[i - 1] else 0.0
    elif base.startswith("donchian"):
        a, b = map(int, base.split("_")[1:])
        held = 0.0
        for i in range(a, n):
            if held == 0 and c[i] > max(h[i - a:i]):
                held = 1.0
            elif held == 1 and c[i] < min(lo[i - b:i]):
                held = 0.0
            d[i] = held
    if rule.endswith("_vol"):               # volume only gates entries
        held = 0.0
        for i in range(n):
            if d[i] == 1.0 and held == 0.0 and not vok[i]:
                d[i] = 0.0
            else:
                held = d[i]
    return d


def simulate(mode, d, h, lo, c, s, i0, i1):
    """Per-bar sleeve returns for bars i0+1..i1 (return of bar j = close j-1 -> close j)."""
    held, rets, trips, spread_paid, placed, filled = 0.0, [], 0, [], 0, 0
    fb, fs = FEES.get(mode, (0.0, 0.0))
    for i in range(i0, i1):
        j = i + 1
        want = d[i]
        if mode in ("mid", "taker"):
            r = 0.0
            if want != held:
                half = s[i] / 2 if mode == "taker" else 0.0
                r -= (fb if want == 1 else fs) + half
                spread_paid.append(s[i])
                held = want
                trips += 1
            if held == 1:
                r += c[j] / c[i] - 1
            rets.append(r)
        else:  # maker
            r = None
            if want != held:
                placed += 1
                if want == 1:
                    lim = c[i] * (1 - s[i] / 2)
                    if lo[j] < lim:
                        r, held, trips, filled = c[j] / lim - 1 - fb, 1.0, trips + 1, filled + 1
                else:
                    lim = c[i] * (1 + s[i] / 2)
                    if h[j] > lim:
                        r, held, trips, filled = lim / c[i] - 1 - fs, 0.0, trips + 1, filled + 1
            if r is None:
                r = c[j] / c[i] - 1 if held == 1 else 0.0
            rets.append(r)
    return rets, trips / 2, spread_paid, (filled / placed if placed else None)


def stats(port, bpd):
    years = len(port) / (bpd * 365)
    eq = 1.0
    for r in port:
        eq *= 1 + r
    m = sum(port) / len(port)
    sd = math.sqrt(sum((r - m) ** 2 for r in port) / len(port))
    return {"cagr": eq ** (1 / years) - 1 if eq > 0 else -1.0,
            "sharpe": m / sd * math.sqrt(bpd * 365) if sd > 0 else 0.0}


def run(data, tf):
    bpd = BPD[tf]
    coins = {k: load(data, k, tf) for k in COINS}
    spreads = {k: ar_spread(v[1], v[2], v[3], 7 * bpd) for k, v in coins.items()}
    voks = {k: vol_ok(v[4], 7 * bpd) for k, v in coins.items()}
    periods = {"all": None, "early": (None, SPLIT), "2025-26": (SPLIT, None)}
    out = {"liquidity": {}, "rules": {}}
    for k, (t, h, lo, c, vidr) in coins.items():
        late = [i for i, x in enumerate(t) if x >= SPLIT]
        early = [i for i, x in enumerate(t) if x < SPLIT and i > 7 * bpd]
        last7 = list(range(len(t) - 7 * bpd, len(t)))
        out["liquidity"][k] = {
            "median_idr_vol_per_bar_2025_26": median(vidr[i] for i in late),
            "zero_volume_bars_2025_26": sum(vidr[i] == 0 for i in late) / len(late),
            "est_spread_median_early": median(spreads[k][i] for i in early),
            "est_spread_median_2025_26": median(spreads[k][i] for i in late),
            "est_spread_last_7d": spreads[k][-1],
            "median_bar_vol_last_7d": median(vidr[i] for i in last7)}
    for rule in RULES[tf]:
        out["rules"][rule] = {}
        des = {k: desired(rule, v[1], v[2], v[3], voks[k]) for k, v in coins.items()}
        for pname, rng in periods.items():
            res = {}
            for mode in ("mid", "taker", "maker"):
                sleeves, trips, sp, fills = [], [], [], []
                for k, (t, h, lo, c, vidr) in coins.items():
                    i0 = max(1, next(i for i, x in enumerate(t) if rng is None or rng[0] is None or x >= rng[0]))
                    i1 = len(t) - 1 if rng is None or rng[1] is None else \
                        next(i for i, x in enumerate(t) if x >= rng[1]) - 1
                    r, tr, spp, fr = simulate(mode, des[k], h, lo, c, spreads[k], i0, i1)
                    sleeves.append(r)
                    trips.append(tr / (len(r) / (bpd * 365)))
                    sp += spp
                    if fr is not None:
                        fills.append(fr)
                port = [sum(x) / len(x) for x in zip(*sleeves)]
                st = stats(port, bpd)
                st["trips_per_coin_yr"] = sum(trips) / len(trips)
                if mode == "mid":
                    tot = sum(sum(x) for x in sleeves) / len(sleeves)
                    st["gross_per_trip"] = tot / max(sum(trips) / len(trips) * len(port) / (bpd * 365), 1e-9)
                if mode == "taker" and sp:
                    st["avg_spread_paid"] = sum(sp) / len(sp)
                if mode == "maker" and fills:
                    st["fill_rate"] = sum(fills) / len(fills)
                res[mode] = st
            out["rules"][rule][pname] = res
    return out


if __name__ == "__main__":
    data, dest = Path(sys.argv[1]), Path(sys.argv[2])
    result = {"tf_60": run(data, "60"), "tf_15": run(data, "15")}
    q = data / "quotes.json"
    if q.exists():
        snaps = json.loads(q.read_text())
        result["live_quotes"] = {
            "n": len(snaps), "from": snaps[0]["time"], "to": snaps[-1]["time"],
            **{k: {"median_spread": median((s[k]["offer"] - s[k]["bid"]) / ((s[k]["offer"] + s[k]["bid"]) / 2)
                                           for s in snaps),
                   "max_spread": max((s[k]["offer"] - s[k]["bid"]) / ((s[k]["offer"] + s[k]["bid"]) / 2)
                                     for s in snaps),
                   "vol_idr_24h": snaps[-1][k]["vol_idr_24h"]} for k in COINS}}
    dest.write_text(json.dumps(result, indent=1))
    for tf in ("tf_60", "tf_15"):
        for rule, per in result[tf]["rules"].items():
            for p, x in per.items():
                print(f"{tf} {rule:20s} {p:8s} mid {x['mid']['cagr']:7.1%} trips {x['mid']['trips_per_coin_yr']:6.0f} "
                      f"gpt {x['mid']['gross_per_trip']:7.3%} | taker {x['taker']['cagr']:7.1%} "
                      f"spr {x['taker'].get('avg_spread_paid', 0):.3%} | maker {x['maker']['cagr']:7.1%} "
                      f"fill {x['maker'].get('fill_rate') or 0:.0%}")
        print(json.dumps(result[tf]["liquidity"], indent=0))
