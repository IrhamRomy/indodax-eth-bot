# Pre-registration: Bitcoin vs US interest rates / news sentiment, and strict buy-sell rules (written 2026-12-10 18:30 WIB, before any result)

Origin: Romy asked to analyse whether Bitcoin will go up using US interest rates or news, and then
buy and sell with strict parameters ("like down ≥ 2%"). Claude does not place trades; this is a
historical test. Context on the day: the Fed raised its target range to 4.00–4.25% on 2026-12-09
(second hike of 2026), BTC ≈ USD 48–50k (≈ 61% below the Oct 2025 high), Fear & Greed index = 5.

## Data (`fetch_btc_macro.py`, pulled 2026-12-10)
- Fed target range: NY Fed EFFR API (official), 2017-01 → 2026-12-08.
- 2-year US Treasury yield: US Treasury daily par yield curve, 2017-01 → 2026-12-09.
- News/sentiment proxy: alternative.me Crypto Fear & Greed index, 2018-02-01 → today. (No free,
  timestamped historical news archive exists; this index aggregates volatility, momentum, social
  media, dominance and trends.)
- BTC: Binance BTCUSDT daily (2017-08-17 →) for the descriptive parts; Indodax BTCIDR daily for the
  trading rules. UTC-day bars. The unfinished bar of 2026-12-10 is dropped.

## Timing (no look-ahead)
Decisions at the UTC daily close of day t. US data (Fed target, 2y yield) dated ≤ t−1 only.
Fear & Greed value of day t (published 00:00 UTC of day t). Position earns from close t.

## Part 1 — event study (descriptive, not a trial)
For every Fed target change since 2017-12 (decision day = day before the NY Fed effective date):
BTCUSDT return from the close of the day before the decision to +1, +7 and +30 days; cuts vs hikes
vs all days.

## Part 2 — do the signals predict the next 30 days? (descriptive)
Mean / median next-30-day BTCUSDT return and share positive, by bucket, full period and by half:
- Fed stance: target upper bound vs 180 days earlier → easing / unchanged / tightening.
- 2y yield vs 90 days earlier → falling / rising.
- Fear & Greed: ≤ 20, 21–49, 50–74, ≥ 75.
Significance from non-overlapping 30-day blocks (Spearman rank correlation of the signal value with
the next-30-day return).

## Part 3 — trading rules (10 trials, fixed now)
Long/flat, 100% BTC or 100% rupiah, Indodax BTCIDR, 2018-07-01 → 2026-12-09.
Halves: A = 2018-07 → 2022-12, B = 2023-01 → 2026-12.
Costs: taker 0.2111% buy, 0.4211% sell (fee + CFX + PPh 22), + 0.015% half-spread per side.
Intraday levels (stop / take-profit) are checked against the daily high/low of later days; stop fill
= min(open, stop level), take-profit fill = max(open, target level); if both are touched on the same
day the stop is assumed first.

Macro / news:
- **M1 RATE_FALLING**: long while the 2y yield is below its level 90 days earlier.
- **M2 FED_NOT_TIGHTENING**: long while the Fed target is ≤ its level 180 days earlier.
- **M3 FEAR_BUY**: buy when Fear & Greed ≤ 20; sell when it is ≥ 50.
- **M4 GREED_FOLLOW**: long while Fear & Greed ≥ 50.
- **M5 TREND+RATE**: long while the 21-day BTC return > 0 AND M1 is on.

Strict price rules:
- **P1 DIP2_TP2_SL2**: buy at the close of a day that fell ≥ 2%; sell at +2% or −2% from entry.
- **P2 DIP2_TP4_SL2**: same entry; sell at +4% or −2%.
- **P3 DIP5_TP5_SL5**: buy at the close of a day that fell ≥ 5%; sell at +5% or −5%.
- **P4 TREND_SL2**: buy at a close with 21-day return > 0; sell at −2% from entry (stop) or at a
  close with 21-day return ≤ 0; after a stop, re-entry at the next close with 21-day return > 0.
- **P5 UP2_TRAIL2**: buy at the close of a day that rose ≥ 2%; sell when price falls 2% below the
  highest close since entry (trailing stop).

Benchmarks (not trials): BTC buy & hold; **T21** = long while 21-day return > 0 (the live bot's
signal on BTC alone).

## Metrics
Net CAGR, Sharpe (daily), max drawdown, share of days invested, round trips per year, mean net
return per round trip, win rate — full period and halves A / B. Today's reading of every signal.

## Decision rule (a rule is a "shadow candidate" only if all hold; never live without Romy's approval)
1. Net CAGR > 0 in both halves.
2. Net Sharpe ≥ T21 + 0.10 over the full period AND ≥ T21 in half B.
3. Deflated Sharpe ≥ 0.95 with N = 111 trials (101 before + these 10); variance from these 10.

Files: `research/btc_macro_rules_study.py`, `results/btc_macro_rules_study.json`,
`RESULTS_btc_macro_rules.md`.
