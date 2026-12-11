# Results: TimesFM 2.5 as-is (zero-shot) vs the 21-day trend rule (2026-12-11)

Pre-registration + security scan: `PREREGISTERED_timesfm.md` (commit 243c5be, before any forecast on
market data). Scripts `timesfm_forecasts.py` (isolated venv, `requirements-timesfm.txt`) and
`timesfm_study.py`; 10,409 forecasts in `results/timesfm_forecasts.csv`; output `results/timesfm_study.json`.
Indodax daily closes, BTC ETH SOL XRP DOGE, 2021-01-01 → 2026-12-10. CPU run: 51 minutes on 2 cores
(0.3 s per forecast). Trials now N = 117.

## Verdict: **all 4 TimesFM rules FAIL; TimesFM does not add to the trend rule.**

| Rule (20% per coin, net of taker costs) | Net/yr | 2021–23 | 2024–26 | After release (2025-09-16 →) | Sharpe | Max DD | Trips/coin/yr | Net per trip |
|---|---|---|---|---|---|---|---|---|
| Buy & hold (benchmark) | +43.6% | +98.9% | +3.1% | −60.8% | 0.84 | −75% | – | – |
| **T21** 21-day trend (benchmark) | **+39.2%** | +51.1% | +27.9% | −18.8% | **1.02** | −55% | 16 | +3.90% |
| TF1 predicted 1-day return > 0 | −12.4% | −0.3% | −23.2% | −41.3% | −0.15 | −79% | 41 | −0.17% |
| TF7 predicted 7-day return > 0 | −11.8% | −10.1% | −13.6% | −27.1% | −0.36 | −66% | 27 | −0.31% |
| TF7C enter > 0.75%, stay > 0 | −3.2% | −3.6% | −2.9% | −9.2% | −0.04 | −46% | 14 | +0.01% |
| TF7+T21 trend AND TimesFM | +0.3% | −1.4% | +2.0% | −3.5% | 0.10 | −40% | 17 | +0.13% |

DSR 0.02–0.16. Zero-cost versions (post-hoc diagnostic): T21 +56.4%/yr; TF1 +18.1%, TF7 +7.0%,
TF7C +7.1%, TF7+T21 +13.7% — below the trend rule even with no fees.
In the post-release period TF7C and TF7+T21 lost less than T21 only because they were in cash more
(24% / 17% of the time invested vs 45%).

## Forecast quality
| | 1 day ahead | 7 days ahead |
|---|---|---|
| Rank correlation, predicted vs actual (monthly mean, t) | −0.031 (t −2.8) | −0.066 (t −3.3) |
| Correct direction | 49.3% | 49.5% |
| Error vs "price stays the same" | 3.7% worse | 6.6% worse |
| Median predicted move / median actual move | 0.37% / 1.73% | 1.21% / 5.26% |
| Predicted "up" / actually up | 38% / 49% | 34% / 48% |
| 10–90% range contained the outcome (target 80%) | 88% | 81% |
After release only (n ≈ 2,250): monthly rank correlation −0.033 (t −1.3) at 1 day, −0.024 (t −0.6) at 7 days.
- The point forecast is no better than assuming no change, and it leans the wrong way: it follows the
  last few days (rank correlation 0.17 with the past 7-day return) but predicts "down" too often.
  Flipping the sign would be data-mining; not tested.
- TF7 holds the same position as T21 only 54% of the time, so "trend AND TimesFM" throws away most of
  the trend rule's winners (+39% → +0.3%).
- The forecast **range** is reasonably calibrated. Its width ranks the next 7 days' absolute move about
  as well as 60-day realised volatility (rank correlation 0.21 vs 0.20; 2024–26: 0.15 vs 0.14) — no
  better than what the bot already uses for sizing.

## Security scan summary
timesfm 2.0.2 + safetensors weights: no malware indicators (Bandit low-severity only, Semgrep 0,
weights hash-verified, HF scans clean); pip-audit clean after upgrading filelock and setuptools.
Details in the pre-registration. 3.0.x adds a pickle-loading path and non-commercial weights — not used.

## Forecast at the 2026-12-10 close (for the record, not a recommendation)
Predicted 7-day return: BTC +2.4%, DOGE +1.5%, SOL +0.3%, ETH −0.3%, XRP −1.8%; 10–90% ranges about
−12% … +19% (BTC) to −20% … +28% (DOGE). 21-day returns −17% … −24% → T21 in cash.

## Decision
Not added to the live bot, the intraday bot or the shadow ledger. Zero-shot TimesFM 2.5 is closed.
Fine-tuning on crypto prices would be a different, GPU-sized project (see Fu et al. 2024, arXiv
2412.09880) and would need its own pre-registration.
