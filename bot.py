"""Indodax multi-coin momentum bot (time-series momentum, vol-targeted, daily).

Same rule as the quant-paper-trial TSMOM strategy:
- For each coin: if its IDR price is higher than LOOKBACK_DAYS days ago, hold it;
  otherwise hold rupiah.
- Position size = TARGET_VOL / coin's annual volatility (60-day), max MAX_WEIGHT
  per coin, max 100% invested in total. The rest stays in rupiah.
- 50% no-trade band: only adjust a coin when its weight is off target by more
  than half the target (saves fees). Exits (target 0) always execute.

Safety:
- Python standard library only (no third-party packages to trust).
- Dry run unless the repo variable LIVE_TRADING is exactly "true".
- Only calls getInfo and trade; withdraw and anything else is refused in code.
- Only talks to https://indodax.com.
- At most one order per coin per side per day (client_order_id), so a re-run
  the same day can't trade twice.
- MAX_TRADE_IDR caps each single order. Coins outside COINS are never touched.

Shared account with the local intraday bot (BOT_SHARE < 1, e.g. 0.5 = 50:50):
- This bot manages BOT_SHARE of the whole Indodax account (rupiah + coins): every target
  weight is multiplied by BOT_SHARE, so at most BOT_SHARE of the account is ever in coins
  and the rest stays rupiah for the intraday bot.
- The intraday bot trades only inside INTRADAY_WINDOW_WIB (default 07:00-15:45, Mon-Fri)
  and sells everything by 15:30 WIB. This bot never trades inside that window, so when it
  runs all coins in the account are its own. A run inside the window only logs signals.
- BOT_SHARE = 1 (default in code): old behaviour, the whole account and no window guard.

ML sleeve (ml/shadow.py, the LightGBM model from quant-paper-trial):
- ML_WEIGHT = 0 (default): shadow mode. The ML signal is computed and logged with the
  orders it *would* place (ML alone and a 50:50 blend), but only TSMOM trades.
  If the ML part fails, it is logged and TSMOM trades normally.
- ML_WEIGHT > 0: final target per coin = (1 - ML_WEIGHT) * TSMOM + ML_WEIGHT * ML.
  If the ML part fails, NO trades are placed that day.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from decimal import ROUND_DOWN, Decimal

BASE = "https://indodax.com"
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) momentum-trader/2.0"  # UAs containing "bot" get HTTP 403

COINS = [c.strip().lower() for c in os.environ.get("COINS", "btc,eth,sol,xrp,doge").split(",") if c.strip()]
LOOKBACK_DAYS = int(os.environ.get("LOOKBACK_DAYS", "21"))
VOL_DAYS = 60
TARGET_VOL = float(os.environ.get("TARGET_VOL", "0.06"))     # per-coin annual vol budget
MAX_WEIGHT = float(os.environ.get("MAX_WEIGHT", "0.25"))     # max share of equity per coin
BAND = 0.5                                                   # no-trade band (fraction of target)
MAX_TRADE_IDR = int(os.environ.get("MAX_TRADE_IDR", "1000000"))
ML_WEIGHT = float(os.environ.get("ML_WEIGHT", "0") or 0)  # 0 = ML in shadow mode (logged, never traded)
if not 0.0 <= ML_WEIGHT <= 1.0:
    raise SystemExit(f"ML_WEIGHT must be between 0 and 1, got {ML_WEIGHT}")
BOT_SHARE = float(os.environ.get("BOT_SHARE", "1") or 1)   # share of the account this bot manages
if not 0.0 < BOT_SHARE <= 1.0:
    raise SystemExit(f"BOT_SHARE must be in (0, 1], got {BOT_SHARE}")
INTRADAY_WINDOW_WIB = os.environ.get("INTRADAY_WINDOW_WIB", "07:00-15:45") or "07:00-15:45"
MAX_SPREAD = 0.01
MIN_VOL30_IDR = float(os.environ.get("MIN_VOL30_IDR", "300000000"))  # safety guard: 30-day median IDR volume
STABLE_PREFIXES = ("usd", "idr", "eur")
STABLE_EXACT = {"dai", "tusd", "fdusd", "busd", "pyusd", "xaut", "paxg"}
BUY_BUFFER = 0.995
ALLOWED_METHODS = {"getInfo", "trade"}
RECORD: dict = {}  # machine-readable summary, printed as one "RESULT_JSON {...}" line at the end


def public_log() -> bool:
    """True unless PUBLIC_LOG is exactly "false". While the repo (and so its Actions logs) is public,
    the log and RESULT_JSON show weights and percentages only: no rupiah balances, coin amounts,
    order sizes or raw Indodax responses. Set the repo variable PUBLIC_LOG=false once it is private."""
    return os.environ.get("PUBLIC_LOG", "true").strip().lower() != "false"


def order_summary(ret: object) -> dict:
    """Size-free summary of a successful trade (private() already raised on failure):
    fee as % of the order value, nothing else (the raw response can include account balances)."""
    ret = ret if isinstance(ret, dict) else {}
    try:
        fee = float(ret.get("fee", 0) or 0)
        gross = float(ret.get("spend_rp") or ret.get("receive_rp") or 0)
        fee_pct = round(100 * fee / gross, 4) if gross > 0 else None
    except (TypeError, ValueError):
        fee_pct = None
    return {"success": True, "fee_pct": fee_pct}


# ---------------------------------------------------------------- HTTP
def _http(url: str, data: bytes | None = None, headers: dict | None = None) -> object:
    if not url.startswith(BASE + "/"):
        raise ValueError(f"refusing to call non-Indodax URL: {url}")
    h = {"User-Agent": USER_AGENT}
    h.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=h, method="POST" if data else "GET")
    with urllib.request.urlopen(req, timeout=20) as r:  # nosec B310 - https://indodax.com only (checked above)
        return json.load(r)


def public(path: str) -> object:
    return _http(BASE + path)


def sign(secret: str, body: str) -> str:
    """HMAC-SHA512 of the url-encoded request body, hex (Indodax 'Sign' header)."""
    return hmac.new(secret.encode(), body.encode(), hashlib.sha512).hexdigest()


def private(method: str, key: str, secret: str, **params) -> dict:
    if method not in ALLOWED_METHODS:
        raise ValueError(f"method {method!r} is not allowed in this bot")
    params = {"method": method, "timestamp": int(time.time() * 1000), "recvWindow": 10000, **params}
    body = urllib.parse.urlencode(params)
    res = _http(BASE + "/tapi", data=body.encode(),
                headers={"Key": key, "Sign": sign(secret, body),
                         "Content-Type": "application/x-www-form-urlencoded"})
    if not isinstance(res, dict) or res.get("success") != 1:
        raise RuntimeError(f"Indodax {method} failed: {res}")
    return res["return"]


def in_intraday_window(ts: float, window: str = INTRADAY_WINDOW_WIB) -> bool:
    """True on Mon-Fri inside the intraday bot's window (WIB = UTC+7, no daylight saving)."""
    wib = datetime.fromtimestamp(ts, timezone(timedelta(hours=7)))
    a, b = window.split("-")
    start = int(a.split(":")[0]) * 60 + int(a.split(":")[1])
    end = int(b.split(":")[0]) * 60 + int(b.split(":")[1])
    return wib.weekday() < 5 and start <= wib.hour * 60 + wib.minute < end


def scale(t: dict[str, float], share: float) -> dict[str, float]:
    return {c: w * share for c, w in t.items()}


# ---------------------------------------------------------------- strategy (pure functions)
def completed_daily_closes(candles: list[dict], now_ts: int) -> list[tuple[int, float]]:
    """Keep only fully closed daily candles (drop today's, still-forming candle)."""
    today_start = now_ts - now_ts % 86400
    rows = sorted((int(c["Time"]), float(c["Close"])) for c in candles)
    return [(t, c) for t, c in rows if t < today_start]


def median_idr_volume(candles: list[dict], now_ts: int, days: int = 30) -> float:
    """Median daily IDR volume (coin volume x close) over the last `days` completed days."""
    today_start = now_ts - now_ts % 86400
    rows = sorted((int(c["Time"]), float(c["Volume"]) * float(c["Close"])) for c in candles
                  if int(c["Time"]) < today_start)[-days:]
    if len(rows) < min(days, 20):
        return float("nan")
    vals = sorted(v for _, v in rows)
    mid = len(vals) // 2
    return vals[mid] if len(vals) % 2 else (vals[mid - 1] + vals[mid]) / 2


def big_coin_watch(tickers: dict, coins: list[str], top: int = 8) -> list[tuple[str, float, bool]]:
    """Top non-stablecoin IDR markets by 24h volume with spread <= 2%: (coin, volume, in bot's list)."""
    out = []
    for k, t in tickers.items():
        if not k.endswith("_idr"):
            continue
        c = k[:-4]
        if c in STABLE_EXACT or c.startswith(STABLE_PREFIXES):
            continue
        try:
            b, a = float(t["buy"]), float(t["sell"])
            if a <= 0 or (a - b) / a > 0.02:  # untradeable (spread > 2%)
                continue
            out.append((c, float(t.get("vol_idr", 0))))
        except (KeyError, TypeError, ValueError):
            continue
    out.sort(key=lambda x: -x[1])
    return [(c, v, c in coins) for c, v in out[:top]]


def momentum(closes: list[float], lookback: int) -> float:
    if len(closes) < lookback + 1:
        raise RuntimeError(f"need {lookback + 1} daily closes, got {len(closes)}")
    return closes[-1] / closes[-1 - lookback] - 1.0


def annual_vol(closes: list[float], days: int = VOL_DAYS) -> float:
    if len(closes) < days + 1:
        raise RuntimeError(f"need {days + 1} daily closes for volatility, got {len(closes)}")
    r = [math.log(closes[k] / closes[k - 1]) for k in range(len(closes) - days, len(closes))]
    m = sum(r) / days
    return math.sqrt(sum((x - m) ** 2 for x in r) / (days - 1)) * math.sqrt(365)


def sma50_on(closes: list[float]) -> bool:
    """Shadow rule SMA50: hold while the latest close is above its 50-day simple average."""
    if len(closes) < 50:
        raise RuntimeError(f"need 50 daily closes for SMA50, got {len(closes)}")
    return closes[-1] > sum(closes[-50:]) / 50


def donchian_on(closes: list[float], enter_n: int = 20, exit_n: int = 10) -> bool:
    """Shadow rule Donchian 20/10: enter when the close beats the highest close of the prior 20
    days, exit when it falls below the lowest close of the prior 10 days. Replayed over the whole
    window (stateless), starting flat."""
    if len(closes) < enter_n + 30:
        raise RuntimeError(f"need {enter_n + 30} daily closes for Donchian, got {len(closes)}")
    on = False
    for i in range(enter_n, len(closes)):
        if on and closes[i] < min(closes[i - exit_n:i]):
            on = False
        elif not on and closes[i] > max(closes[i - enter_n:i]):
            on = True
    return on


ALT_RULES = {"SMA50": sma50_on, "DONCHIAN_20_10": donchian_on}


def target_weights(signals: dict[str, tuple[float, float]], target_vol: float = TARGET_VOL,
                   max_weight: float = MAX_WEIGHT) -> dict[str, float]:
    """signals: coin -> (momentum return, annual vol). Returns coin -> target weight."""
    w = {c: (min(target_vol / v, max_weight) if r > 0 and v > 0 else 0.0) for c, (r, v) in signals.items()}
    total = sum(w.values())
    return {c: x / total for c, x in w.items()} if total > 1 else w


def plan_orders(targets: dict[str, float], holdings: dict[str, Decimal], bids: dict[str, float],
                idr_free: float, mins: dict[str, tuple[float, float]],
                band: float = BAND, max_trade_idr: int = MAX_TRADE_IDR) -> tuple[list[dict], list[dict]]:
    """Return (sell_orders, buy_wishes). Buy wishes carry 'want_idr' and are sized later from real IDR."""
    equity = idr_free + sum(float(holdings.get(c, 0)) * bids[c] for c in bids)
    sells, buys = [], []
    if equity <= 0:
        return sells, buys
    for c, t in targets.items():
        if c not in bids:
            continue
        held = holdings.get(c, Decimal(0))
        cur = float(held) * bids[c] / equity
        min_idr, min_coin = mins[c]
        if (t == 0 and cur > 0) or (t > 0 and cur - t > band * t):
            amount = held if t == 0 else Decimal(str((cur - t) * equity / bids[c]))
            amount = min(amount, held, Decimal(str(max_trade_idr)) / Decimal(str(bids[c])))
            amount = amount.quantize(Decimal("0.00000001"), rounding=ROUND_DOWN)
            if amount >= Decimal(str(min_coin)) and float(amount) * bids[c] >= min_idr:
                sells.append({"coin": c, "type": "sell", "order_type": "market", c: f"{amount:f}"})
        elif t > 0 and t - cur > band * t:
            want = min((t - cur) * equity, max_trade_idr)
            if want >= min_idr:
                buys.append({"coin": c, "want_idr": want, "min_idr": min_idr})
    return sells, buys


def size_buys(buys: list[dict], idr_free: float) -> list[dict]:
    """Turn buy wishes into market orders that fit the rupiah actually available."""
    budget = idr_free * BUY_BUFFER
    total = sum(b["want_idr"] for b in buys)
    scale = min(1.0, budget / total) if total > 0 else 0.0
    out = []
    for b in buys:
        idr = math.floor(b["want_idr"] * scale)
        if idr >= b["min_idr"]:
            out.append({"coin": b["coin"], "type": "buy", "order_type": "market", "idr": idr})
    return out


# ---------------------------------------------------------------- main
def log(msg: str) -> None:
    print(msg, flush=True)
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(msg + "\n\n")


def balances(key: str, secret: str) -> tuple[float, dict[str, Decimal]]:
    bal = private("getInfo", key, secret)["balance"]
    return float(bal.get("idr", 0)), {c: Decimal(str(bal.get(c, "0"))) for c in COINS}


def send(order: dict, key: str, secret: str, live: bool, day: str) -> None:
    order = dict(order)
    coin = order.pop("coin")
    order["client_order_id"] = f"tsmom-{day}-{coin}-{order['type']}"
    if public_log():
        log(f"- {order['type'].upper()} {coin.upper()} (market order; size hidden in public log)")
    else:
        log(f"- {order['type'].upper()} {coin.upper()}: `{order}`")
    if live:
        res = private("trade", key, secret, pair=f"{coin}_idr", **order)
        if public_log():
            summ = order_summary(res)
            RECORD.setdefault("orders_sent", []).append({"coin": coin, "type": order["type"], **summ})
            log(f"  → sent, success={summ['success']}, fee {summ['fee_pct']}% of order value")
        else:
            RECORD.setdefault("orders_sent", []).append({"coin": coin, **order, "response": res})
            log(f"  → sent, Indodax response: `{res}`")


def blend(a: dict[str, float], b: dict[str, float], wb: float) -> dict[str, float]:
    """(1 - wb) * a + wb * b, per coin."""
    return {c: (1 - wb) * a.get(c, 0.0) + wb * b.get(c, 0.0) for c in set(a) | set(b)}


def fmt_weights(t: dict[str, float]) -> str:
    return ", ".join(f"{c.upper()} {t.get(c, 0.0):.0%}" for c in COINS) + f" | rupiah {1 - sum(t.values()):.0%}"


ML_DETAIL: dict = {}


def ml_part(coins: list[str]) -> tuple[dict[str, float] | None, str]:
    """Run the ML sleeve. Returns (targets or None, markdown log)."""
    try:
        here = os.path.dirname(os.path.abspath(__file__))
        if here not in sys.path:  # python -I leaves the script folder off sys.path
            sys.path.insert(0, here)
        from ml.shadow import ml_targets  # heavy deps (lightgbm/pandas) only loaded here
        r = ml_targets(coins)
    except Exception as e:
        return None, f"ML signal unavailable: {type(e).__name__}: {e}"
    d = r["detail"]
    ML_DETAIL.update(decision_bar=str(d["decision_bar"]),
                     prob={k: float(v) for k, v in d["prob"].items()}, on={k: bool(v) for k, v in d["on"].items()})
    rows = [f"ML decision bar {d['decision_bar']:%Y-%m-%d %H:%M} UTC (Binance 4h data)",
            "", "| Coin | P(up) | ML says | ML weight |", "|---|---|---|---|"]
    for s in sorted(d["prob"]):
        c = s.replace("USDT", "").lower()
        note = "" if c in coins else " (not in bot coin list → stays rupiah)"
        rows.append(f"| {c.upper()} | {d['prob'][s]:.3f} | {'long' if d['on'][s] else 'flat'} | "
                    f"{d['weights_usdt'][s]:.0%}{note} |")
    return r["targets"], "\n".join(rows)


def describe(orders: list[dict], bids: dict[str, float], equity: float | None = None) -> str:
    """Orders in words. With `equity` given, sizes are shown as % of equity instead of rupiah."""
    parts = []
    for o in orders:
        c = o["coin"]
        idr = o["idr"] if o["type"] == "buy" else float(o[c]) * bids[c]
        size = f"≈{idr / equity:.0%} of equity" if equity else f"≈Rp{idr:,.0f}"
        parts.append(f"{o['type']} {c.upper()} {size}")
    return ", ".join(parts) or "no orders"


def main() -> int:
    live = os.environ.get("LIVE_TRADING", "").strip().lower() == "true"
    key = os.environ.get("INDODAX_API_KEY", "").strip()
    secret = os.environ.get("INDODAX_API_SECRET", "").strip()
    now = int(time.time())
    day = datetime.now(timezone.utc).strftime("%Y%m%d")
    RECORD.clear()  # one record per run (also keeps tests independent)
    log(f"### Run {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC — mode: {'LIVE' if live else 'DRY RUN'}")
    RECORD.update(time=datetime.now(timezone.utc).isoformat(timespec="seconds"), live=live,
                  ml_weight=ML_WEIGHT, bot_share=BOT_SHARE, coins={}, orders_sent=[])

    pairs = {p["id"]: p for p in public("/api/pairs")}
    tickers = public("/api/summaries")["tickers"]

    signals, bids, mins, alt_signals = {}, {}, {}, {}
    rows = ["| Coin | Price (bid) | 21d return | Vol (yr) | Status |", "|---|---|---|---|---|"]
    for c in COINS:
        p, t = pairs.get(f"{c}idr"), tickers.get(f"{c}_idr")
        if not p or not t:
            rows.append(f"| {c.upper()} | – | – | – | not listed, skipped |")
            continue
        bid, ask = float(t["buy"]), float(t["sell"])
        spread = (ask - bid) / ask if ask else 1.0
        candles = public(f"/tradingview/history_v2?symbol={c.upper()}IDR&tf=1D"
                         f"&from={now - 150 * 86400}&to={now}")
        daily = completed_daily_closes(candles, now)
        problem = None
        if p.get("is_maintenance") or p.get("is_market_suspended"):
            problem = "maintenance"
        elif spread > MAX_SPREAD:
            problem = f"spread {spread:.2%} too wide"
        elif not daily or now - daily[-1][0] > 2 * 86400 + 3600:
            problem = "stale price data"
        closes = [x for _, x in daily]
        try:
            r, v = momentum(closes, LOOKBACK_DAYS), annual_vol(closes)
        except RuntimeError as e:
            problem, r, v = problem or str(e), float("nan"), float("nan")
        v30 = median_idr_volume(candles, now)
        exit_only = not problem and not (v30 >= MIN_VOL30_IDR)
        status = problem or (f"low liquidity (30d median Rp{v30:,.0f}) → exit only" if exit_only else "ok")
        rows.append(f"| {c.upper()} | {bid:,.0f} | {r:+.1%} | {v:.0%} | {status} |")
        RECORD["coins"][c] = {"bid": bid, "ask": ask, "ret21": r, "vol": v, "vol30_idr": v30,
                              "status": "ok" if exit_only else status, "exit_only": exit_only,
                              "min_idr": float(p["trade_min_base_currency"]),
                              "min_coin": float(p["trade_min_traded_currency"])}
        if problem:
            continue  # leave this coin untouched today
        # safety guard: a coin whose liquidity dried up is never bought; any holding is sold
        signals[c], bids[c] = ((-1.0 if exit_only else r), v), bid
        for name, rule in ALT_RULES.items():  # shadow-only rules (logged, never traded)
            try:
                on = rule(closes) and not exit_only
            except RuntimeError:
                on = False
            alt_signals.setdefault(name, {})[c] = ((1.0 if on else -1.0), v)
        mins[c] = (float(p["trade_min_base_currency"]), float(p["trade_min_traded_currency"]))
    log("\n".join(rows))
    watch = big_coin_watch(tickers, COINS)
    RECORD["big_coin_watch"] = [{"coin": c, "vol24h_idr": v, "in_bot": b} for c, v, b in watch]
    log("Big-coin watch (top IDR markets by 24h volume, stablecoins excluded): "
        + ", ".join(f"{c.upper()}{'' if b else '*'} Rp{v / 1e9:.1f}B" for c, v, b in watch)
        + " — * = not traded by the bot (memes and coins that failed the tests stay out on purpose)")

    tsmom = target_weights(signals)
    log("TSMOM target: " + fmt_weights(tsmom))
    alt_targets = {name: target_weights(sig) for name, sig in alt_signals.items()}
    RECORD["alt_targets"] = alt_targets
    for name, t in alt_targets.items():
        log(f"Shadow rule {name} target (not traded): " + fmt_weights(t))

    ml, ml_log = ml_part(list(bids))
    RECORD.update(tsmom_target=tsmom, ml_target=ml, ml_detail=ML_DETAIL or None,
                  ml_error=None if ml is not None else ml_log)
    log(f"#### ML sleeve — {'SHADOW (not traded)' if ML_WEIGHT == 0 else f'LIVE, weight {ML_WEIGHT:.0%}'}")
    log(ml_log)
    if ml is None and ML_WEIGHT > 0:
        log("ML is part of live trading but failed today → no trades placed.")
        return 1
    if ml is not None:
        log("ML target: " + fmt_weights(ml))
    targets = blend(tsmom, ml, ML_WEIGHT) if (ml is not None and ML_WEIGHT > 0) else tsmom
    log("**Trading target:** " + fmt_weights(targets))
    RECORD["trading_target"] = targets
    if BOT_SHARE < 1:
        log(f"Shared account: this bot manages {BOT_SHARE:.0%} of the Indodax account; the rest is the "
            f"intraday bot's. Account-level target: " + fmt_weights(scale(targets, BOT_SHARE)))
        if in_intraday_window(now):
            RECORD["skipped"] = f"inside the intraday bot's window ({INTRADAY_WINDOW_WIB} WIB, Mon-Fri)"
            log(f"Inside the intraday bot's trading window ({INTRADAY_WINDOW_WIB} WIB, Mon-Fri) → "
                "no orders this run; signals logged only.")
            return 0

    if not key or not secret:
        log("No API key set — signals only.")
        return 0

    idr_free, holdings = balances(key, secret)
    equity = idr_free + sum(float(holdings[c]) * bids[c] for c in bids)
    held = ", ".join(f"{float(holdings[c]):.8g} {c.upper()}" for c in COINS if holdings[c] > 0) or "no coins"
    stuck = [c for c in COINS if holdings[c] > 0 and c not in bids]
    if stuck:
        RECORD["warnings"] = [f"holding {c.upper()} but it could not be traded today "
                              f"({RECORD['coins'].get(c, {}).get('status', 'not listed / delisted')})" for c in stuck]
        log("**WARNING:** " + "; ".join(RECORD["warnings"]) + ". Check Indodax announcements (delisting?).")
    now_w = {c: float(holdings[c]) * bids[c] / equity for c in bids} if equity > 0 else {}
    sleeve_w = scale(now_w, 1 / BOT_SHARE)  # weights within this bot's share (comparable to its targets)
    if public_log():
        log("Current holdings, share of this bot's capital (public log: weights only): " + fmt_weights(sleeve_w))
        RECORD.update(live_weights=sleeve_w, live_invested=sum(sleeve_w.values()),
                      account_invested=sum(now_w.values()))
    else:
        log(f"Account equity ≈ Rp{equity:,.0f} (free rupiah Rp{idr_free:,.0f} + {held}); "
            f"this bot manages {BOT_SHARE:.0%} ≈ Rp{equity * BOT_SHARE:,.0f}")
        RECORD.update(equity=equity * BOT_SHARE, account_equity=equity, idr_free=idr_free,
                      live_invested=sum(sleeve_w.values()),
                      holdings={c: str(q) for c, q in holdings.items() if q > 0})

    if ml is not None and ML_WEIGHT == 0:
        for name, t in (("ML alone", ml), ("50:50 TSMOM+ML", blend(tsmom, ml, 0.5))):
            s_, b_ = plan_orders(scale(t, BOT_SHARE), holdings, bids, idr_free, mins)
            freed = sum(float(o[o["coin"]]) * bids[o["coin"]] for o in s_)
            would = s_ + size_buys(b_, idr_free + freed)
            pub = equity if public_log() else None
            RECORD.setdefault("shadow_orders", {})[name] = describe(would, bids, pub) if pub else would
            log(f"Shadow — {name} would place: {describe(would, bids, pub)}")

    sells, buys = plan_orders(scale(targets, BOT_SHARE), holdings, bids, idr_free, mins)
    if not sells and not buys:
        log("Within the no-trade band (or below Indodax minimums). No trade today.")
        return 0

    if not live:
        sell_idr = sum(float(o[o["coin"]]) * bids[o["coin"]] for o in sells)
        log("Planned orders (DRY RUN — nothing sent):")
        for o in sells + size_buys(buys, idr_free + sell_idr):
            send(o, key, secret, False, day)
        log("Set repo variable LIVE_TRADING=true to trade.")
        return 0

    log("Orders:")
    for o in sells:
        send(o, key, secret, True, day)
    if buys:
        if sells:
            time.sleep(3)
        idr_free, _ = balances(key, secret)  # real rupiah after the sells
        for o in size_buys(buys, idr_free):
            send(o, key, secret, True, day)
    return 0


def print_record(code: int, error: str | None = None) -> None:
    RECORD.update(exit_code=code, error=error)
    print("RESULT_JSON " + json.dumps(RECORD, default=str, sort_keys=True), flush=True)


if __name__ == "__main__":
    try:
        rc = main()
        print_record(rc)
        sys.exit(rc)
    except Exception as e:  # fail loudly so GitHub emails you
        log(f"ERROR: {type(e).__name__}: {e}")
        print_record(1, f"{type(e).__name__}: {e}")
        sys.exit(1)
