# Results: Bitcoin vs US interest rates / news sentiment, and strict buy-sell rules (2026-12-10)

Pre-registration `PREREGISTERED_btc_macro_rules.md` (commit d072244, before any result). Script
`btc_macro_rules_study.py`, data `fetch_btc_macro.py` (NY Fed target range, US Treasury 2y yield,
alternative.me Fear & Greed, Binance BTCUSDT, Indodax BTCIDR). Output `results/btc_macro_rules_study.json`.
Trials now N = 111.

## Verdict: **no rule is a shadow candidate.** Rates carry a weak signal; strict 2% rules lose money.

### Part 3 — trading rules (Indodax BTCIDR, 2018-07 → 2026-12-09, net of taker costs)
| Rule | Net/yr | 2018–22 | 2023–26 | Sharpe | Max DD | Round trips/yr | Net per trip | Win rate |
|---|---|---|---|---|---|---|---|---|
| Buy & hold (benchmark) | +31.7% | +26.4% | +38.0% | 0.78 | −74% | – | – | – |
| T21: 21-day trend (benchmark) | +47.2% | +63.0% | +31.0% | 1.20 | −55% | 15 | +3.5% | 33% |
| M1 2y yield falling | +33.6% | +49.5% | +17.4% | 0.94 | −60% | 7 | +6.7% | 53% |
| M2 Fed not tightening | +31.3% | +39.6% | +22.5% | 0.83 | −60% | 0.2 | – | – |
| M3 buy extreme fear (≤ 20), sell at 50 | −11.6% | −21.4% | +0.9% | −0.14 | −73% | 1.9 | −2.9% | 44% |
| M4 hold while greed (≥ 50) | +36.2% | +59.7% | +13.6% | 1.05 | −54% | 12 | +4.1% | 37% |
| M5 trend AND 2y falling | +33.1% | +46.0% | +19.7% | 1.14 | −36% | 10 | +3.3% | 45% |
| P1 buy ≥ 2% dip, sell +2% / −2% | −40.7% | −45.4% | −34.8% | −3.20 | −99% | 54 | −0.95% | 43% |
| P2 buy ≥ 2% dip, sell +4% / −2% | −35.9% | −40.4% | −30.2% | −1.94 | −98% | 51 | −0.83% | 31% |
| P3 buy ≥ 5% dip, sell +5% / −5% | −16.9% | −27.2% | −3.3% | −0.93 | −80% | 12 | −1.38% | 43% |
| P4 trend + strict 2% stop | +32.3% | +41.7% | +22.4% | 0.92 | −65% | 25 | +1.7% | 19% |
| P5 buy ≥ 2% up day, 2% trailing stop | −7.3% | −6.1% | −8.7% | −0.15 | −77% | 42 | −0.09% | 29% |

Every trial fails "Sharpe ≥ T21 + 0.10" and "Sharpe ≥ T21 in 2023–26". DSR 0.00 for all (variance is
inflated by P1's −3.2 Sharpe; the verdict does not rest on it).

Checks (post-hoc, not part of the decision): P1 at zero cost −15.4%/yr; P1 with take-profit assumed
first on days that touch both levels −15.8%/yr (74 of 452 exits touched both). BTC's median daily
high–low range is 3.0%, and on 32% of days the low is ≥ 2% below the previous close — a 2% stop is
inside ordinary daily noise. After a ≥ 2% down day the next day averages +0.23% (55% up) vs +0.12%
(52%) on all days: far below the 0.66% round-trip cost.

### Part 1 — the 30 days after Fed rate changes (BTCUSDT, since 2017-12)
| | n | +1 day | +7 days | +30 days | Up after 30 days |
|---|---|---|---|---|---|
| Cuts | 11 | −0.5% | +0.4% | −1.6% | 36% |
| Hikes | 17 | +1.3% | −2.1% | −4.0% | 29% |
| All days | – | +0.2% | +0.8% | +3.3% | 53% |
Small samples; the decision day itself has no usable pattern. (2026-09-16 hike: +11.6% after 7 days, +7.9% after 30.)

### Part 2 — next-30-day BTC return by signal state (2018-02 →)
| State | Mean | Median | Share up | 2018–22 mean | 2023–26 mean |
|---|---|---|---|---|---|
| 2y yield lower than 90 days ago | +8.1% | +4.7% | 63% | +11.3% | +4.9% |
| 2y yield higher | +0.1% | −1.2% | 47% | −1.1% | +2.0% |
| Fed easing (vs 180 days ago) | +1.3% | +0.3% | 51% | +2.0% | +0.7% |
| Fed unchanged | +8.0% | +4.2% | 60% | +9.9% | +5.5% |
| Fed tightening | +1.7% | +0.2% | 50% | +0.0% | +4.6% |
| Fear & Greed ≤ 20 | +4.7% | +3.2% | 62% | +5.5% | +2.9% |
| Fear & Greed 21–49 | +0.9% | +0.2% | 51% | −0.1% | +3.0% |
| Fear & Greed 50–74 | +4.2% | +1.5% | 53% | +4.5% | +4.1% |
| Fear & Greed ≥ 75 | +11.1% | +3.7% | 56% | +16.9% | +1.1% |
| All days | +3.6% | +1.4% | 54% | +3.8% | +3.4% |
Rank correlation on non-overlapping 30-day blocks (n = 107): 2y change −0.23 (p 0.02; 2018–22 −0.31,
2023–26 −0.10 p 0.49); Fed stance −0.05 (p 0.59); Fear & Greed +0.06 (p 0.52).
→ Only the 2-year yield direction shows a link, and it has faded since 2023.

## Reading at the 2026-12-09 close (facts, not a forecast)
- Fed: raised to 4.00–4.25% on 2026-12-09 (2nd hike of 2026), two more projected for 2027 → tightening.
- 2y yield 4.83%, +0.40 pp vs 90 days ago → rising.
- Fear & Greed 5 (27 days in a row ≤ 20). BTC 21-day return −20%; ≈ 60% below the Oct 2025 high;
  low USD 40,833 on 2026-12-05, close 50,433 on 12-09.
- Rules: T21, M1, M2, M4, M5 all say cash. Only M3 (fear) and P5 (up-day) say buy — both lost money in the test.
- Post-hoc base rates (few independent episodes): 2y rising + Fed tightening → next 30 days mean −3.3%,
  40% up (n = 855 days, ~7 episodes, mostly 2018 and 2022); Fear & Greed ≤ 10 → +4.1%, 64% up (n = 69).
  The two point in opposite directions; neither is reliable.

## Decision
Nothing added to the live bot or the shadow ledger. The live daily TSMOM21 rule stays; it is in cash.
No stop-loss added (also rejected in the 2026-11-22 risk-control study).
