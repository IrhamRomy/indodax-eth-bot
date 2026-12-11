"""TimesFM 2.5 zero-shot daily forecasts for the 5 live coins — see PREREGISTERED_timesfm.md.

Needs an isolated venv with timesfm==2.0.2 + torch (CPU is enough) and the weights in a local
directory (google/timesfm-2.5-200m-pytorch, revision 1d952420…, model.safetensors sha256 2f776efe…).
Usage: HF_HUB_OFFLINE=1 python research/timesfm_forecasts.py <data_dir> <model_dir> <out_csv>
  step 1 (if <data_dir>/<coin>_1d.json is missing) downloads Indodax daily candles;
  step 2 appends forecasts to <out_csv>; safe to re-run, it resumes where it stopped.
"""
import csv
import hashlib
import json
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

COINS = ["btc", "eth", "sol", "xrp", "doge"]
START, END = "2021-01-01", "2026-12-10"   # END = last complete UTC bar at registration
CONTEXT, MIN_CONTEXT, HORIZON, BATCH = 512, 128, 7, 64
WEIGHTS_SHA256 = "2f776efe6245e42b24bc4153ffdf61810140210e4bd3b01fb21f7aa779ab6ce8"
URL = "https://indodax.com/tradingview/history_v2?"
FIELDS = (["coin", "date", "close", "n_ctx"] + [f"p{h}" for h in range(1, 8)]
          + ["q10_1", "q90_1", "q10_7", "q90_7"])


def fetch(data):
    data.mkdir(parents=True, exist_ok=True)
    for c in COINS:
        f = data / f"{c}_1d.json"
        if f.exists():
            continue
        url = f"{URL}symbol={c.upper()}IDR&tf=1D&from=1483228800&to={int(time.time())}"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 research"})
        with urllib.request.urlopen(req, timeout=60) as r:  # nosec B310 (fixed https host)
            rows = json.load(r)
        out = sorted({datetime.fromtimestamp(int(x["Time"]), tz=timezone.utc).strftime("%Y-%m-%d"):
                      float(x["Close"]) for x in rows}.items())
        f.write_text(json.dumps([[d, v] for d, v in out if d <= END]))


def main(data, model_dir, out_csv):
    fetch(data)
    h = hashlib.sha256()
    with open(Path(model_dir) / "model.safetensors", "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 24), b""):
            h.update(chunk)
    if h.hexdigest() != WEIGHTS_SHA256:
        raise SystemExit("weights hash mismatch — refusing to load")

    import timesfm
    import torch
    torch.set_num_threads(2)
    torch.manual_seed(0)
    model = timesfm.TimesFM_2p5_200M_torch.from_pretrained(str(model_dir), torch_compile=False)
    model.compile(timesfm.ForecastConfig(
        max_context=CONTEXT, max_horizon=64, normalize_inputs=True, use_continuous_quantile_head=True,
        force_flip_invariance=True, infer_is_positive=True, fix_quantile_crossing=True))

    done = set()
    if out_csv.exists():
        with open(out_csv) as fh:
            done = {(r["coin"], r["date"]) for r in csv.DictReader(fh)}
    else:
        with open(out_csv, "w", newline="") as fh:
            csv.writer(fh).writerow(FIELDS)

    tasks = []
    for c in COINS:
        rows = json.loads((data / f"{c}_1d.json").read_text())
        dates, closes = [r[0] for r in rows], np.array([r[1] for r in rows], dtype=np.float64)
        for i, d in enumerate(dates):
            if START <= d <= END and i + 1 >= MIN_CONTEXT and (c, d) not in done:
                tasks.append((d, c, closes[max(0, i + 1 - CONTEXT): i + 1]))
    tasks.sort(key=lambda t: (t[0], t[1]))
    print(f"{len(done)} done, {len(tasks)} to do", flush=True)
    t0 = time.time()
    for k in range(0, len(tasks), BATCH):
        batch = tasks[k:k + BATCH]
        point, quant = model.forecast(horizon=HORIZON, inputs=[b[2].copy() for b in batch])
        with open(out_csv, "a", newline="") as fh:
            w = csv.writer(fh)
            for (d, c, ctx), p, q in zip(batch, point, quant):
                w.writerow([c, d, repr(float(ctx[-1])), len(ctx)] + [repr(float(x)) for x in p[:7]]
                           + [repr(float(q[0, 1])), repr(float(q[0, 9])), repr(float(q[6, 1])), repr(float(q[6, 9]))])
        if (k // BATCH) % 10 == 0:
            print(f"{k + len(batch)}/{len(tasks)} {batch[-1][0]} {time.time() - t0:.0f}s", flush=True)
    print("finished", flush=True)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]))
