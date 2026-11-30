# Results: intraday cost hurdle on Indodax, with bid/offer and volume (2026-11-30, descriptive)

Script `intraday_cost_hurdle_study.py`, data `fetch_intraday_data.py` (Indodax 1h bars 2023-01-01 →
2026-11-30, 15m bars 2024-01-01 → 2026-11-30, 30 live best bid/offer snapshots 2026-11-30 22:41–22:46 WIB).
Output `results/intraday_cost_hurdle_study.json`. Not pre-registered (descriptive); the 17 rules
below count as trials (N = 74 → 91).

## Costs per round trip (Indodax Pro IDR, after the 1 Oct 2026 CFX cut)
- Maker: 0.1111% buy + 0.3211% sell = **0.432%** (0.10% fee + 0.0111% CFX each side, + 0.21% PPh 22 on sells).
- Taker: 0.2111% + 0.4211% = **0.632%**, plus half the bid/offer spread on each side.
- Spread, live median (30 snapshots): BTC 0.03%, ETH 0.12%, SOL 0.11%, XRP 0.12%, DOGE 0.09%.
  Abdi–Ranaldo estimate from bars, median 2025–26: 0.10–0.19% — same order, slightly higher.
- Maker fills modelled: limit at bid/offer, filled only if the next bar trades through it.
  Fill rate 55–80%.

## Rules (long/flat, 20% per coin, BTC ETH SOL XRP DOGE). `_vol` = only enter when the bar's IDR
volume is above its 7-day median.

| Rule | Bars | Gross/yr | Round trips/coin/yr | Gross per round trip | Taker net/yr | Maker net/yr |
|---|---|---|---|---|---|---|
| Trend 24 h | 1h | +18.8% | 429 | 0.06% | −95.8% | −87.4% |
| Trend 24 h, volume filter | 1h | +28.3% | 297 | 0.10% | −87.4% | −75.2% |
| Trend 6 h | 1h | +5.0% | 885 | 0.01% | −99.9% | −99.1% |
| Fade last bar | 1h | +20.4% | 2,246 | 0.01% | −100% | −100% |
| Breakout 24/12 h | 1h | +35.8% | 111 | 0.32% | −42.5% | −28.4% |
| Breakout, volume filter | 1h | +36.0% | 109 | 0.32% | −41.5% | −28.3% |
| 21-day trend checked hourly | 1h | +41.2% | 80 | 0.52% | −23.3% | −5.9% |
| Trend 4 h | 15m | +0.1% | 865 | 0.01% | −99.9% | −98.1% |
| Fade last bar | 15m | +28.4% | 8,964 | 0.00% | −100% | −100% |
| Breakout 24/12 h | 15m | +27.1% | 131 | 0.22% | −52.9% | −38.4% |
(all = 2023/24 → 2026-11; other `_vol` variants in the JSON, none changes the picture)

## Findings
- No intraday rule earns its cost. Best gross per round trip 0.32% vs 0.43% maker floor.
- The volume filter cuts trades ~30–40% and raises gross per trip a little (trend 24h 0.06% → 0.10%),
  still 4–6× too small.
- 2025–26: most rules lose before costs; buy & hold −31%/yr.
- 15-minute "fade" profit is bid/offer bounce in last-trade closes; earns 0.00–0.01% per trip.
