# indodax-eth-bot (multi-coin momentum)

Small live-trading bot for **Indodax IDR markets**, run once a day (16:07 WIB) by GitHub Actions.
Default coins: **BTC, ETH, SOL, XRP, DOGE** (the most liquid majors on Indodax).

## The rule (same as the TSMOM strategy in `quant-paper-trial`)
1. For each coin: if its price is higher than 21 days ago → hold it; otherwise → rupiah.
2. Size: `6% ÷ coin's yearly volatility`, max 25% per coin, max 100% in total. The rest stays in rupiah.
   Example: BTC at 34% vol → 18% of the account; a coin at 50% vol → 12%.
3. 50% no-trade band: a coin is only re-sized when it's off target by more than half its target (saves fees).
   Exits (signal turns negative) always execute. Sells go first, then buys with the freed rupiah.

> The edge is **not proven**. Treat this as a small-money experiment.

## Backtest on Indodax's own prices (2022-01-01 → 2026-11-22, 0.32% cost per trade, signal from previous close)
| Strategy | CAGR | Sharpe | Max drawdown |
|---|---|---|---|
| ETH-only momentum (old version) | −0.1% | 0.20 | −52.5% |
| 5-coin equal-weight momentum | +19.8% | 0.67 | −40.1% |
| **5-coin vol-targeted momentum (this bot)** | **+15.4%** | **0.87** | **−22.0%** |
| BTC buy & hold | +10.5% | 0.45 | −63.3% |

Caveats: the 5 coins were chosen because they are big *today* (hindsight bias), one backtest period only,
and 2022 still lost 12%. Reproduce with `cd research && python3 fetch.py && python3 bt.py`.

## ML sleeve (shadow mode)
The LightGBM model from `quant-paper-trial` (files in `ml/`: unchanged `features.py`, `model.txt`
with SHA-256 check) runs every day **in shadow mode**: the run summary shows its P(up) per coin,
its target weights, and the orders that **ML alone** and a **50:50 TSMOM+ML** blend *would* place on
your real balance — but only TSMOM trades.
- Signal = the paper trial's exactly (same Binance 4h data, same decision bar, same 0.55/0.50 rule);
  the on/off memory is replayed from the last ~2 months of decisions instead of stored.
- BNB, ADA and AVAX are in the model but not traded here; their share stays in rupiah.
- Backtest at ~0.30% cost (paper-trial data): ML −0.2%/yr vs TSMOM +4.8%/yr. Not proven yet.
- **To go live later:** repo variable `ML_WEIGHT` = `0.5` (final weight = 50% TSMOM + 50% ML).
  Recommended only after the paper-trial verdict (23 Mar 2027) and with ≥ Rp1,000,000.
  With `ML_WEIGHT` > 0, if the ML part fails on a day, **no** trades are placed that day.
- Dependencies: `requirements-ml.txt` (same hash-pinned, wheels-only set as the paper trial).
  If they fail to install, shadow mode just logs "ML signal unavailable" and TSMOM carries on.

## Safety guard and big-coin watch
- A coin whose 30-day median IDR volume falls below Rp300M (repo variable `MIN_VOL30_IDR`) is
  "exit only": never bought, and any holding is sold. A held coin that can't be traded
  (delisted / suspended) raises a WARNING in the summary.
- Every run lists the top Indodax IDR markets by 24h volume (stablecoins and spreads > 2% excluded).
  Coins marked * are not traded on purpose. To change the coin list, set the repo variable `COINS`
  — ideally after re-running `research/universe_memes_study.py` (see research/RESULTS_*.md:
  an automatic top-5-by-volume list and meme coins both tested worse).

## Shadow rules (since 2026-11-23, never traded)
Two alternative signals that looked better in backtests but are unproven run as shadow lines:
**SMA50** (hold while close > 50-day average) and **DONCHIAN_20_10** (20-day breakout in, 10-day
low out). Each run logs their targets and RESULT_JSON `alt_targets`; the nightly check-in follows
them in `reviews/shadow_ledger.csv` with Rp1M virtual capital and real costs, next to TSMOM,
ML_alone and Blend_50_50. How they will be judged on 2027-03-23 is fixed in
research/PREREGISTERED_shadow_rules_verdict.md.

## How much to deposit
Indodax's minimum order is Rp10,000. A typical position is 10–18% of the account and a re-size is ~half of that,
so below ~**Rp500,000** many adjustments are too small to place. Rp1,000,000+ works smoothly.
The bot manages `BOT_SHARE` of the whole Indodax account (rupiah + coins) — keep savings elsewhere.

## 50:50 with the local intraday bot (from 2026-12-11)
- `BOT_SHARE` = **0.5** (workflow default; repo variable `BOT_SHARE` overrides, `1` = whole account).
  Every target is multiplied by 0.5, so at most half the account is ever in this bot's coins; the other
  half stays rupiah for the intraday bot that runs on Romy's laptop/phone (`indodax-intraday`, not in this repo).
- The intraday bot trades Mon–Fri 07:00–15:30 WIB and sells everything by 15:30. This bot **never trades
  Mon–Fri 07:00–15:45 WIB** (`INTRADAY_WINDOW_WIB`), so when it trades, every coin in the account is its own.
  A run inside the window logs signals only (`"skipped"` in RESULT_JSON).
- Schedule moved from 04:07 to **09:07 UTC (16:07 WIB)**. GitHub's delay keeps it inside the same UTC day.
- `live_invested` / `live_weights` are now shares of this bot's half (comparable to the TSMOM shadow line);
  `account_invested` is the share of the whole account.
Coins not in `COINS` are never touched.

## Safety design
- TSMOM core is standard-library Python only; the ML sleeve uses hash-pinned wheels (lightgbm, numpy, pandas).
- **Dry run by default.** Trades only if repo variable `LIVE_TRADING` = `true`.
- Code can only call `getInfo` and `trade`, only on https://indodax.com; withdraw is refused in code.
- API key must have **view + trade only** (no withdraw).
- Max one order per coin per side per day (`client_order_id`); `MAX_TRADE_IDR` caps each order (default Rp1,000,000).
- A coin is skipped for the day if it's in maintenance, its spread is > 1%, or its price data is stale.
- Workflow has `contents: read` only; `actions/checkout` pinned to a commit SHA.

## Setup
1. Indodax → Trade API (**V1**) → key with **View + Trade** only.
2. GitHub repo → Settings → Secrets and variables → Actions → **Secrets**: `INDODAX_API_KEY`, `INDODAX_API_SECRET`.
3. Actions → *daily-trade* → **Run workflow** → check the summary (signal table, equity, planned orders).
4. Go live: **Variables** → `LIVE_TRADING` = `true`. Stop: delete it (and delete the API key in an emergency).

Optional variables: `COINS` (e.g. `btc,eth,sol`), `MAX_TRADE_IDR` (e.g. `2000000`), `ML_WEIGHT` (default `0` = shadow).

## Costs and tax (Nov 2026)
- Market orders pay Indodax's all-in taker fee (check your rate in Indodax Profile).
- Sells carry final PPh 22 of 0.21% (PMK 50/2025), withheld by Indodax.
- Backtest turnover ≈ 18× equity per year → ~6% of equity per year in costs. Costs are the main enemy.

## Note on Trade API V1
Indodax will retire V1 (legacy `/tapi`) after an announced date. Migrate to TAPI v2 before then.

## Tests
`python3 -I -m unittest discover -s tests -v` — includes Indodax's official signing test vector and fake-exchange end-to-end tests.
