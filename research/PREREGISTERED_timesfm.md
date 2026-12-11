# Pre-registration: TimesFM 2.5 as-is (zero-shot) on the 5 live coins vs the 21-day trend rule (written 2026-12-11 22:40 WIB, before any forecast on market data)

Origin: Romy asked to scan the TimesFM package, then test TimesFM 2.5 as-is on the 5 coins against
the 21-day trend rule. Only a synthetic sine-wave smoke test was run before this file.

## Security scan (done before this file)
- Package: PyPI `timesfm` by Google Research (authors' google.com addresses; github.com/google-research/timesfm).
  Scanned 2.0.2 (2026-07-02, the last release with only the 2.5 code) and 3.0.2 (2026-09-09, latest).
  No `setup.py` (no install-time code); wheel and sdist Python files identical for 3.0.2.
- Bandit: 2.0.2 → only B110 (one try/except-pass around a config download) and asserts in tests.
  3.0.2 adds B614 (`torch.load` of local .pt/.pth files in the 3.0 loader — a pickle path, not used for
  2.5) and B615 (unpinned Hugging Face downloads in the MLX loader).
  Semgrep (p/python, p/secrets, p/supply-chain): 0 findings. No exec / eval / subprocess / sockets /
  env-var or home-directory access in 2.0.2; the only network call is `hf_hub_download`.
- Weights: `google/timesfm-2.5-200m-pytorch`, Apache-2.0, **safetensors** (no pickle), 925,181,104 bytes,
  revision 1d952420fba87f3c6dee4f240de0f1a0fbc790e3, sha256 2f776efe6245e42b24bc4153ffdf61810140210e4bd3b01fb21f7aa779ab6ce8
  (matches the Hub's LFS hash); header parsed: 232 float32 tensors, 231.3M parameters, no metadata.
  Hugging Face security scans: done, no files with issues.
- Dependencies (isolated venv, Python 3.13): torch 2.15.0+cpu, numpy 2.5.5, huggingface_hub 2.7.0,
  safetensors 0.8.0, pandas 3.1.2, scipy 1.18.1. pip-audit flagged filelock 4.2.4 (3 CVEs) and the
  venv's setuptools 78.1.0 → upgraded to filelock 4.5.0 / setuptools 84.2.1 → no known vulnerabilities.
- **Decision: use timesfm==2.0.2** (sha256 wheel c7bde94b…b08071, sdist b03885d3…333da3), weights
  loaded from a local directory with `HF_HUB_OFFLINE=1`. TimesFM 3.0 weights are not used (non-commercial
  licence). The model never sees API keys; it runs in research only.

## Data
Indodax daily IDR candles (UTC days) for BTC, ETH, SOL, XRP, DOGE, full history. Test period
**2021-01-01 → 2026-12-10**. A coin is eligible once it has ≥ 128 daily closes (SOL from 2022-03).
Sub-periods: P1 = 2021-01 → 2023-12, P2 = 2024-01 → 2026-12, **C = 2025-09-16 → 2026-12-10**
(after the TimesFM 2.5 release on 2025-09-15: the only part that cannot have been in its training data).

## Forecast setup (fixed; "as-is" = the README example flags, no training, no tuning)
At the close of each UTC day t, per coin: input = the last 512 daily closes in rupiah (fewer if the
coin is younger), `ForecastConfig(max_context=512, max_horizon=64, normalize_inputs=True,
use_continuous_quantile_head=True, force_flip_invariance=True, infer_is_positive=True,
fix_quantile_crossing=True)`, horizon 7. (README uses max_context=1024; 512 chosen for CPU time.)
Predicted h-day return = point forecast for day t+h ÷ close(t) − 1. No look-ahead.

## Trading rules (4 trials, fixed now)
Long/flat per coin, 20% of capital per coin, decided at each daily close; portfolio return = mean of
the five sleeves. Costs: taker buy 0.2111%, sell 0.4211% (fee + CFX + PPh 22), plus half-spread per
side 0.015% (BTC) / 0.06% (others).
- **TF1**: long while the predicted 1-day return > 0.
- **TF7**: long while the predicted 7-day return > 0.
- **TF7C**: enter when the predicted 7-day return > 0.75% (≈ one round trip incl. spread); stay while > 0.
- **TF7+T21**: long while the 21-day return > 0 AND the predicted 7-day return > 0.
Benchmarks (not trials): **T21** = long while the 21-day return > 0 (same sizing and costs);
equal-weight buy & hold.

## Forecast-quality metrics
For h = 1 and 7: Spearman rank correlation of predicted vs realised return (pooled; mean of monthly
values with t-stat), share of correct directions, mean absolute error ÷ that of "no change" (random
walk), coverage of the 10–90% interval (should be 80%). Descriptive: does the 7-day interval width
rank the next 7 days' absolute move better than 60-day realised volatility does?

## Decision rule (a rule is a "shadow candidate" only if all hold; never live without Romy's approval)
1. Net CAGR > 0 in both P1 and P2.
2. Net Sharpe ≥ T21 + 0.10 over the full period AND ≥ T21 in period C.
3. Mean monthly rank correlation at the rule's horizon > 0 with t ≥ 2.0.
4. Deflated Sharpe ≥ 0.95 with N = 117 trials (113 before + these 4); variance from these 4.
"TimesFM adds to the trend rule" only if TF7+T21 meets rule 2.

Files: `research/timesfm_forecasts.py` (needs the venv), `research/timesfm_study.py`,
`results/timesfm_forecasts.csv`, `results/timesfm_study.json`, `RESULTS_timesfm.md`.
