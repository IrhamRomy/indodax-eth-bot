# Pre-registration: intraday ML with bid/offer and volume features (written 2026-11-30 22:50 WIB, before any model result)

Origin: Romy asked to add bid, offer and volume parameters ("from free TradingView, security scanned"),
train a model on them, and explain the result. Context: the descriptive cost-hurdle study
(`intraday_cost_hurdle_study.py`, run the same evening) found no simple intraday rule that earns its
Indodax round-trip cost (≥ 0.43% maker / ≥ 0.63% taker + spread). This study asks whether a model
that sees bid/offer and volume information can.

## Data source decision (security + licence scan, done before this file)
Scanned: `tvdatafeed` (rongardF GitHub), `tradingview-datafeed` 2.1.1, `tradingview-ta` 3.3.0,
`tradingview-scraper` 0.4.21 (PyPI). Bandit: only B113 (requests without timeout). Semgrep
(p/python, p/secrets): 0 findings. No exec/eval/pickle/base64 payloads; endpoints are TradingView only.
Problems: tvdatafeed sends a TradingView username/password over its own login call and pins 2020-era
dependencies (pandas 1.0.5, websocket-client 0.57) that do not build on Python 3.13;
tradingview-scraper rotates Googlebot user-agents (impersonation) and pins requests 2.32.4
(PYSEC-2026-2275, fixed in 2.33.0). None of them returns historical bid/offer — TradingView bars
are OHLCV only. TradingView's Terms of Use forbid automated data collection and the use of its data
for algorithmic trading. **Decision: TradingView is not used.** The same INDODAX symbols are served by
Indodax's own TradingView-format endpoint (`/tradingview/history_v2`), which is used instead.

## Data (1-hour bars, 2023-01-01 → 2026-11-30 14:00 UTC; coins BTC ETH SOL XRP DOGE)
- Indodax IDR OHLCV (`research/fetch_intraday_data.py candles`).
- Binance USDT 1h klines from data-api.binance.vision: volume, **taker-buy volume** (aggressor lifted
  the offer) and trade count. Taker-sell = volume − taker-buy (aggressor hit the bid).
- Historical quotes do not exist for free anywhere (Indodax keeps none; TradingView has none), so
  **bid/offer is represented by (a) estimated spread and (b) aggressor-side volume.**

## Features (known at the close of hour t; no look-ahead)
- **P (price)**: log return 1h, 4h, 24h, 168h; realised vol (std of 1h log returns) 24h and 168h;
  position in the 24h high–low range; BTC log return 1h and 24h; hour of day (UTC); day of week; coin id.
- **B (bid/offer)**: Abdi–Ranaldo (2017) spread estimate on Indodax bars, 24h and 168h windows;
  Binance taker imbalance (2·takerbuy/volume − 1) over 1h, 4h, 24h.
- **V (volume)**: log(Indodax IDR volume 1h / median of previous 168h); log(Indodax 24h IDR volume /
  mean daily volume over previous 168h); share of zero-volume Indodax bars in the last 24h;
  log(Binance volume 1h / median previous 168h); log(Binance trades 1h / median previous 168h).

## Models (4 trials, fixed now; no tuning, no other variants)
- **M_full** = P + B + V, **M_price** = P only.
- Target: forward log return of the Indodax close over **H = 4h** and **H = 24h**.
- LightGBM 4.7.0 regressor, fixed: num_leaves 15, learning_rate 0.03, 300 trees, min_data_in_leaf 500,
  feature_fraction 0.8, bagging_fraction 0.8 (freq 1), lambda_l2 1.0, seed 7. One model pooled over coins.
- Walk-forward: retrain on the first hour of each month; training rows end H hours + 24h (purge +
  embargo, López de Prado 2018) before the month starts; first training row after a 168h warm-up.
  Out-of-sample: **2024-01-01 → 2026-11-30** (35 months).

## Trading rule (long/flat, 20% of capital per coin)
Decisions on a fixed grid every H hours (H=4: 00,04,…,20 UTC; H=24: 00 UTC). Enter long when the
predicted H-hour log return > 0.432% (maker round-trip cost); stay long while prediction > 0;
otherwise cash. Returns are close-to-close on Indodax.
Costs: **maker** 0.1111% buy / 0.3211% sell, fills assumed (optimistic); **taker** 0.2111% buy /
0.4211% sell + half the Abdi–Ranaldo spread (168h) on each side.

## Metrics
OOS Spearman IC between prediction and realised return (pooled, and mean of monthly ICs with t-stat),
hit rate of trades, gross return per round trip, net CAGR / Sharpe / max drawdown for maker and taker,
round trips per coin per year, by period **2024** and **2025-01 → 2026-11**; LightGBM gain importance;
block permutation importance (shuffle all B, or all V, features across rows within each OOS month,
re-predict, IC drop) for M_full.

## Decision rule (all must hold for a model to be called "useful"; even then NOT traded live —
at most a shadow line, and only with Romy's approval)
1. Net **taker** CAGR > 0 in both 2024 and 2025–26.
2. Mean monthly OOS IC > 0 with t-stat ≥ 2.0.
3. Deflated Sharpe (net taker, hourly returns) ≥ 0.95 with N = 95 trials
   (74 before today + 17 cost-hurdle rules today + these 4); trial-Sharpe variance taken from today's
   21 intraday trials.
**"Bid/offer + volume add value"** only if M_full IC exceeds M_price IC by ≥ 0.01 in both 2024 and
2025–26 at the same H.

## Files
`research/intraday_ml_study.py`, `research/fetch_binance_1h.py`, results in
`research/results/intraday_ml_study.json`, write-up in `research/RESULTS_intraday_ml.md`.
