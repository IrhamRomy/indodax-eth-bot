"""Data for the BTC macro/news + strict-rule study (stdlib only, fixed https hosts).
Usage: python -I research/fetch_btc_macro.py <out_dir>
Writes: fed_target.json   [[date, lower, upper], ...]  NY Fed EFFR API (official target range)
        ust2y.json        [[date, 2-year Treasury par yield], ...]  US Treasury daily yield curve
        fng.json          [[date, Fear & Greed value], ...]  alternative.me (news/sentiment proxy)
        btcusdt_1d.json   [[date, o, h, l, c], ...]  Binance spot
        btcidr_1d.json    [[date, o, h, l, c], ...]  Indodax
"""
import csv
import io
import json
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ALLOWED = ("https://markets.newyorkfed.org/api/rates/unsecured/effr/search.json?",
           "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/",
           "https://api.alternative.me/fng/?", "https://data-api.binance.vision/api/v3/klines?",
           "https://indodax.com/tradingview/history_v2?")


def get(url):
    if not url.startswith(ALLOWED):
        raise ValueError(f"refusing unexpected URL: {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 research"})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=90) as r:  # nosec B310 (https allow-list above)
                return r.read().decode("utf-8")
        except Exception:  # noqa: BLE001 - retry transient errors
            time.sleep(3 * (attempt + 1))
    raise RuntimeError(f"failed: {url}")


def day(ts):
    return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%d")


def main(out):
    out.mkdir(parents=True, exist_ok=True)
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    year = int(today[:4])

    d = json.loads(get(f"{ALLOWED[0]}startDate=2017-01-01&endDate={today}"))
    fed = sorted([r["effectiveDate"], r["targetRateFrom"], r["targetRateTo"]] for r in d["refRates"]
                 if r.get("targetRateTo") is not None)
    (out / "fed_target.json").write_text(json.dumps(fed))

    y2 = {}
    for y in range(2017, year + 1):
        txt = get(f"{ALLOWED[1]}{y}/all?type=daily_treasury_yield_curve&field_tdr_date_value={y}&page&_format=csv")
        for row in csv.DictReader(io.StringIO(txt)):
            if row.get("2 Yr"):
                m, dd, yy = row["Date"].split("/")
                y2[f"{yy}-{m}-{dd}"] = float(row["2 Yr"])
        time.sleep(0.5)
    (out / "ust2y.json").write_text(json.dumps(sorted(y2.items())))

    f = json.loads(get(f"{ALLOWED[2]}limit=0&format=json"))
    (out / "fng.json").write_text(json.dumps(sorted([day(r["timestamp"]), int(r["value"])] for r in f["data"])))

    rows, t = [], 1502928000000  # 2017-08-17
    while True:
        k = json.loads(get(f"{ALLOWED[3]}symbol=BTCUSDT&interval=1d&startTime={t}&limit=1000"))
        if not k:
            break
        rows += [[day(r[0] // 1000)] + [float(x) for x in r[1:5]] for r in k]
        t = k[-1][0] + 86400000
        if len(k) < 1000:
            break
    (out / "btcusdt_1d.json").write_text(json.dumps(rows))

    k = json.loads(get(f"{ALLOWED[4]}symbol=BTCIDR&tf=1D&from=1483228800&to={int(time.time())}"))
    idr = sorted({day(r["Time"]): [float(r["Open"]), float(r["High"]), float(r["Low"]), float(r["Close"])]
                  for r in k}.items())
    (out / "btcidr_1d.json").write_text(json.dumps([[a] + b for a, b in idr]))
    for name in ("fed_target", "ust2y", "fng", "btcusdt_1d", "btcidr_1d"):
        x = json.loads((out / f"{name}.json").read_text())
        print(name, len(x), x[0][0], x[-1][0], file=sys.stderr)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
