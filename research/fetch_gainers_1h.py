"""1h Indodax candles for every IDR pair listed today, for the top-gainer study.
Usage: python -I research/fetch_gainers_1h.py <out_dir> <from_unix> [to_unix]
Stays under Indodax's public limit (180 requests/min). Saves <out_dir>/<coin>.json as
[[t, o, h, l, c, base_volume], ...] and <out_dir>/pairs.json. Survivorship: only pairs listed now."""
import json
from concurrent.futures import ThreadPoolExecutor
import sys
import time
import urllib.request
from pathlib import Path

BASE = "https://indodax.com/"
CHUNK = 27 * 86400  # 648 bars per request (endpoint returns at most 649 1h bars)
WORKERS = 3  # each worker sleeps 1 s per request -> <= 180 requests/min


def get(path):
    url = BASE + path
    if not url.startswith(BASE + ("tradingview/history_v2?", "api/pairs")[path.startswith("api/")]):
        raise ValueError(url)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 research"})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:  # nosec B310 (fixed https host)
                return json.load(r)
        except Exception:  # noqa: BLE001 - retry transient errors
            time.sleep(3 * (attempt + 1))
    return []


def main(out, t0, t1):
    out.mkdir(parents=True, exist_ok=True)
    pairs = [p for p in get("api/pairs") if p.get("base_currency") == "idr"]
    (out / "pairs.json").write_text(json.dumps(pairs))
    def one(ip):
        i, p = ip
        coin, f = p["traded_currency"], out / f"{p['traded_currency']}.json"
        if f.exists():
            return
        rows, a = {}, t0
        while a < t1:
            b = min(a + CHUNK, t1)
            for r in get(f"tradingview/history_v2?symbol={p['symbol']}&tf=60&from={a}&to={b}") or []:
                rows[int(r["Time"])] = [float(r["Open"]), float(r["High"]), float(r["Low"]),
                                        float(r["Close"]), float(r["Volume"])]
            a = b
            time.sleep(1.0)
        f.write_text(json.dumps([[t] + v for t, v in sorted(rows.items())]))
        if i % 25 == 0:
            print(i, len(pairs), coin, len(rows), flush=True)

    with ThreadPoolExecutor(WORKERS) as ex:
        list(ex.map(one, enumerate(pairs)))


if __name__ == "__main__":
    main(Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]) if len(sys.argv) > 3 else int(time.time()))
