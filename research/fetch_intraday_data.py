"""Fetch data for the intraday cost-hurdle study (stdlib only).
Usage:
  python -I research/fetch_intraday_data.py candles <out_dir>      # 1h from 2023-01, 15m from 2024-01
  python -I research/fetch_intraday_data.py quotes <out_dir> N S   # N live best bid/offer snapshots, S s apart
history_v2 returns at most ~1,000 bars per request, so the range is fetched in chunks
(24 days for 1h, 6 days for 15m) and de-duplicated by timestamp."""
import json
import sys
import time
import urllib.request
from pathlib import Path

COINS = ["btc", "eth", "sol", "xrp", "doge"]
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) momentum-trader/2.0"}


def get(url):
    if not url.startswith("https://indodax.com/"):
        raise ValueError(f"refusing unexpected URL: {url}")
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:  # nosec B310 (https allow-list above)
        return json.load(r)


def candles(out):
    now = int(time.time())
    for tf, start, chunk in [("60", 1672531200, 24 * 86400), ("15", 1704067200, 6 * 86400)]:
        for c in COINS:
            rows, a = {}, start
            while a < now:
                b = min(a + chunk, now)
                for r in get(f"https://indodax.com/tradingview/history_v2?symbol={c.upper()}IDR&tf={tf}&from={a}&to={b}"):
                    rows[int(r["Time"])] = [float(r["Open"]), float(r["High"]), float(r["Low"]),
                                            float(r["Close"]), float(r["Volume"])]
                a = b
            data = sorted(rows.items())
            (out / f"{c}_{tf}.json").write_text(json.dumps(data))
            print(tf, c, len(data), file=sys.stderr)


def quotes(out, n, gap):
    snaps = []
    for i in range(n):
        t = get("https://indodax.com/api/ticker_all")["tickers"]
        snaps.append({"time": int(time.time()), **{c: {"bid": float(t[f"{c}_idr"]["buy"]),
                                                       "offer": float(t[f"{c}_idr"]["sell"]),
                                                       "vol_idr_24h": float(t[f"{c}_idr"]["vol_idr"])}
                                                   for c in COINS}})
        if i < n - 1:
            time.sleep(gap)
    (out / "quotes.json").write_text(json.dumps(snaps))


if __name__ == "__main__":
    out = Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    if sys.argv[1] == "candles":
        candles(out)
    else:
        quotes(out, int(sys.argv[3]), float(sys.argv[4]))
