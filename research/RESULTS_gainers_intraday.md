# Results: intraday trading of top-gainer coins on Indodax (2026-12-10)

Pre-registration `PREREGISTERED_gainers_intraday.md` (commit d82efc2, before any result). Script
`gainers_intraday_study.py`, data `fetch_gainers_1h.py`, output `results/gainers_intraday_study.json`.
Data: 1h candles of all 434 IDR pairs listed on 2026-12-10 (406 with ≥ 200 bars), 2025-12-01 → 2026-12-10.
Median 45 pairs per hour pass the Rp300M/24h liquidity filter. Trials now N = 101.

## Verdict: **all 6 strategies FAIL; they lose money even before costs**

| Strategy (buy top 5 liquid gainers) | Positions/day | Gross per position | Net per position (maker, best case) | Net per position (taker + spread) | Hit rate (taker) | Net CAGR (both halves) |
|---|---|---|---|---|---|---|
| 24h gainers, hold 1h | 23 | −2.67% | −3.11% | −5.38% | 12% | −100% |
| 24h gainers, hold 4h | 11 | −3.67% | −4.10% | −6.34% | 17% | −100% |
| 24h gainers, hold 24h | 4.3 | −4.36% | −4.79% | −7.10% | 22% | −100% |
| 1h gainers, hold 1h | 100 | −1.21% | −1.65% | −3.82% | 10% | −100% |
| 1h gainers, hold 4h | 24 | −1.95% | −2.39% | −4.47% | 16% | −100% |
| 1h gainers, hold 24h | 4.3 | −3.89% | −4.32% | −6.53% | 22% | −100% |

DSR 0.00 for all. The taker spread uses max(Abdi–Ranaldo estimate, 0.25%); for pumping coins this
estimate averages ~2% round trip, above the live snapshot (0.55% median for today's liquid top-20
gainers). The maker column (fees only, no spread, every fill assumed) is already deeply negative,
so the verdict does not depend on the spread estimate.

## Event study: what happens after a coin is a top-5 liquid gainer (all hours, n ≈ 43,800)
| Signal | Next 1h mean / median | Next 4h | Next 24h | Share up after 24h | 24h excess vs liquid market |
|---|---|---|---|---|---|
| 24h gain | −0.41% / −0.19% | −1.08% / −1.02% | −3.74% / −5.06% | 31% | −2.95% |
| 1h gain | −0.98% / −0.70% | −1.53% / −1.35% | −3.02% / −3.43% | 31% | −2.22% |

The bigger the gain, the bigger the fall. 24h gainers up > 50% (n = 6,562): next 24h mean −11.7%,
median −17.2%. 1h gainers up > 50% in one hour (n = 202): next 24h mean −26.0%, median −33.3%.
Mean reversion holds in both halves; survivorship bias (delisted coins missing) makes the true
picture worse, not better.

## Caveats
- Close-to-close returns on last-trade prices: part of the 1h fall is bid/offer bounce (the gain often
  ends on a buy at the offer). The 24h results are too large to be explained by that.
- Indodax spot has no short selling, so the reversal cannot be traded by shorting.

## Decision
No gainer strategy is added, live or shadow. Practical lesson: do not buy coins because they are on
the top-gainer list.
