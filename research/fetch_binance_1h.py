"""Binance spot 1h klines for the intraday ML study (stdlib only).
Kline column 9 = taker-buy base volume (aggressor lifted the offer); volume - taker-buy = aggressor
hit the bid. Saved rows: [open_time_s, close, volume, taker_buy_volume, n_trades].
Usage: python -I research/fetch_binance_1h.py <out_dir>"""
import json
import sys
import time
import urllib.request
from pathlib import Path

COINS = ["btc", "eth", "sol", "xrp", "doge"]
START_MS = 1672531200 * 1000  # 2023-01-01 UTC
BASE = "https://data-api.binance.vision/api/v3/klines"


def get(url):
    if not url.startswith(BASE + "?"):
        raise ValueError(f"refusing unexpected URL: {url}")
    with urllib.request.urlopen(url, timeout=60) as r:  # nosec B310 (https allow-list above)
        return json.load(r)


def main(out):
    out.mkdir(parents=True, exist_ok=True)
    end = int(time.time() * 1000)
    for c in COINS:
        rows, t = [], START_MS
        while t < end:
            d = get(f"{BASE}?symbol={c.upper()}USDT&interval=1h&startTime={t}&limit=1000")
            if not d:
                break
            rows += [[r[0] // 1000, float(r[4]), float(r[5]), float(r[9]), int(r[8])] for r in d]
            t = d[-1][0] + 3600 * 1000
        (out / f"bn_{c}_60.json").write_text(json.dumps(rows))
        print(c, len(rows), file=sys.stderr)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
