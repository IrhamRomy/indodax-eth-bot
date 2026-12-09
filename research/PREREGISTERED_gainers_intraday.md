# Pre-registration: intraday trading of top-gainer coins on Indodax (written 2026-12-10 07:05 WIB, before any result)

Origin: Romy asked whether intraday trading of "gainer" coins (Indodax's top % movers) is worth doing.
Claude will not place real trades itself; this is a historical test only.

## Data
Indodax 1h candles for every IDR pair listed on 2026-12-10 (434 pairs), 2025-12-01 00:00 UTC →
2026-12-10 (`fetch_gainers_1h.py`). **Survivorship bias:** pairs delisted during the year are missing;
delisted coins usually crashed, so results are biased in favour of gainer strategies.
Live snapshot 2026-12-10 06:45 WIB (`/api/summaries`, best bid/offer): 46 of 433 pairs have 24h volume
≥ Rp300M; median spread of today's top-20 gainers 3.6% (all) / 0.55% (≥ Rp300M); all liquid pairs 0.51%.

## Universe at hour t
Pairs whose trailing-24h IDR volume (sum of base volume × close over the last 24 bars) ≥ Rp300M
(same threshold as the live bot's guard) and with ≥ 168 hours of history.

## Strategies (6 trials, fixed now)
Signal at the close of hour t: **S24** = 24h return (what Indodax shows as "top gainers"), or
**S1** = 1h return. Buy the top 5 liquid pairs by the signal (signal must be > 0), equal weight
(20% each, cash otherwise), hold **H = 1, 4 or 24 hours** on a fixed UTC grid, then re-select.
A pair that stays in the top 5 is not re-traded. Entry/exit at the bar close (optimistic: a real
bot sees the list a few seconds/minutes later).

## Costs
- **Main (taker)**: buy 0.2111% + sell 0.4211% (fee + CFX + 0.21% PPh 22 on sells), plus half the
  spread on each side; spread = max(Abdi–Ranaldo estimate over the previous 168h, 0.25%).
- **Best case (maker)**: 0.1111% buy + 0.3211% sell, no spread, every order filled (unrealistic for
  coins that are moving fast).

## Descriptive event study (not a trial)
For every hour, the top-5 liquid 24h gainers: mean and median forward return over 1h, 4h, 24h, and
excess over the equal-weight liquid universe; split by gain size (10–20%, 20–50%, > 50%).

## Metrics
Per strategy: net CAGR, Sharpe (daily), max drawdown, trades per day, mean gross and net return per
position, hit rate (share of positions with net return > 0), median and 95th-percentile position return,
by half: H1 = 2025-12-01 → 2026-05-31, H2 = 2026-06-01 → 2026-12-10.

## Decision rule ("worth trading" needs all; even then only a shadow line, with Romy's approval)
1. Net (taker) CAGR > 0 in H1 and in H2.
2. t-stat of mean daily net return ≥ 2.0 over the full period.
3. Deflated Sharpe ≥ 0.95 with N = 101 trials (95 before + these 6); trial-Sharpe variance from these 6.

Files: `research/gainers_intraday_study.py`, `results/gainers_intraday_study.json`,
`RESULTS_gainers_intraday.md`.
