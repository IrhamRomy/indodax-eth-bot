# Results: intraday ML with bid/offer and volume features (2026-11-30)

Pre-registration: `PREREGISTERED_intraday_ml.md` (commit 5bfbb0d, pushed before any model was run).
Script `intraday_ml_study.py`; data `fetch_intraday_data.py` + `fetch_binance_1h.py`;
output `results/intraday_ml_study.json`. Out-of-sample 2024-01-01 → 2026-11-30, monthly retrain.
Trials now N = 95.

## Verdict (pre-registered rule): **no model is useful; bid/offer + volume do NOT add value**

| Model | OOS IC (monthly mean, t) | Round trips/coin/yr | Gross per round trip | Taker net 2024 | Taker net 2025–26 | Maker net 2025–26 | DSR | Useful |
|---|---|---|---|---|---|---|---|---|
| M_full, 4h | 0.035 (t 3.78) | 32 | 0.83% | +13.7% | −6.8% | +2.5% | 0.00 | no |
| M_price, 4h | 0.026 (t 2.39) | 33 | 1.01% | +28.5% | −5.3% | +4.3% | 0.00 | no |
| M_full, 24h | 0.042 (t 1.98) | 37 | 1.13% | +38.5% | −2.7% | +11.6% | 0.00 | no |
| M_price, 24h | 0.035 (t 1.65) | 34 | 1.13% | +22.4% | +2.1% | +13.8% | 0.00 | no |

Full OOS (taker): M_full 4h −0.2%/yr Sharpe 0.11, MaxDD −29%; M_price 4h +5.2%, 0.33, −28%;
M_full 24h +9.9%, 0.45, −38%; M_price 24h +8.7%, 0.42, −33%. Buy & hold 2025–26 ≈ −31%/yr.

Added value of bid/offer + volume (IC M_full − M_price, needs ≥ 0.01 in both periods):
4h: 2024 +0.005, 2025–26 +0.008 → no. 24h: 2024 +0.002, 2025–26 +0.010 → no.

## What the models learned
- Gain importance is led by price features: 168h return, BTC 24h return, 24h/168h realised volatility,
  hour of day, day of week. Best non-price features: `vol24_rel` (5.7–6.1%) and `ar_spread168` (7.7% at 24h).
- Block permutation (shuffle block within each OOS month, IC drop): bid/offer 0.008 (4h) and 0.018
  (24h; 0.028 in 2025–26); volume 0.003 (4h) and 0.001 (24h). The bid/offer signal comes mostly from
  the 168h spread estimate, which moves with volatility, so it overlaps with the price block.
- The Binance taker imbalance (aggressor buys vs sells) carries almost no information at 1h–24h.

## Why it differs from the simple rules
The models trade ~33 round trips/coin/yr, not hundreds, and only when the predicted move beats
0.43%, so gross per round trip (0.8–1.1%) does clear the taker cost on average. That is the useful
lesson: **trade rarely and only when the expected move is several times the cost.** But the edge was
earned mostly in the 2024 bull market and nearly vanished in 2025–26 at taker cost.

## Deflated Sharpe note
The pre-registered DSR takes the trial-Sharpe variance from today's 21 intraday trials. The
high-frequency rules have taker Sharpes as low as −149, which makes the variance huge and every
DSR 0.00. Post-hoc sensitivity (NOT part of the decision): with the variance of the 4 ML trials only,
DSR = 0.53 (M_price 24h) and 0.54 (M_full 24h); probability that the true Sharpe > 0 is only
0.76–0.78. The conclusion does not change.

## Decision
Nothing added to the live bot or the shadow ledger. The live daily TSMOM21 rule stays unchanged.
Re-test only if Indodax costs fall a lot (e.g. PPh 22 on sells removed) or with ≥ 2 more years of data.
