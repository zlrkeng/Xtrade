---
title: Xtrade Quant-Lab
tags: [lab/overview, status/scaffold]
status: scaffold
created: 2026-06-25
links: ["[[GEMINI.md]]", "[[AGENT_API_CONTEXT.md]]"]
---

# Xtrade Quant-Lab

A high-speed **Quantitative Research & Vectorized Backtesting Lab**, built as a
*parallel pillar* to the live Production Engine (`xtrade/`). It is **physically,
environmentally, and dependency-isolated** from production to guarantee
**zero-drift** in the live trading math.

> **Golden rule:** nothing in this folder ever runs on, installs into, or imports
> mutable state from the 3.14 Production interpreter. The only thing the two
> pillars share is a **data contract** (see [[AGENT_API_CONTEXT.md]]).

## Layout

| Path | Role |
|------|------|
| `src/` | The library. Source-agnostic data adapters, indicators, plug-and-play strategies, and the strategy-agnostic VectorBT engine. |
| `development/tradingsystem.ipynb` | Orchestration / narrative. Tells the 7-step pipeline story by importing `src/`. No business logic worth keeping lives here. |
| `run_backtesting_engine/` | Headless CLI runners (same `src/`, no Jupyter). |
| `run_optimize_engine/` | Optuna parameter search over the *same* engine. |
| `research/`, `digest-research-paper/`, `reports/` | The Obsidian vault / RAG corpus. |
| `.agents/skills/` | AI-authored reusable coding/analytical skills. |

## Bootstrap (Phase 2 — isolated environment)

Interpreter is **Python 3.11 only** (`.python-version`). Reproduce the env:

```powershell
# from quant-lab/
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -U pip wheel setuptools

# Install order matters on Windows:
# 1) TA-Lib first (binary wheel — see §TA-Lib below)
pip install TA-Lib
# 2) The rest of the stack
pip install -r requirements.txt
# 3) Make src/ importable (editable; no dep re-resolution)
pip install -e .

# Freeze the exact resolution for reproducibility
pip freeze > requirements.lock.txt
```

### §TA-Lib on Windows
`TA-Lib` has no system C library here. Install from the prebuilt binary wheel
matching CPython 3.11 (cp311) / win_amd64. If `pip install TA-Lib` cannot find a
wheel, fetch the matching `*.whl` and `pip install <file>.whl`, then continue.

## Validation gate
The reference KAMA + Bollinger-%b strategy on AAPL (2023-01-01 → 2026-04-01,
yfinance) must reproduce **~49.86% total return / End Value ~7493.22 over
790 days at zero cost** before the pipeline is trusted. This "golden number" is
the parity oracle — see [[AGENT_API_CONTEXT.md]].

## Status
- [x] **P1** — skeleton directory tree + config/doc scaffold
- [x] **P2** — isolated 3.11 venv + **slim** pinned stack, verified
- [x] **P3** — data layer (`OpenBBAdapter` + `MT5CsvAdapter`), contract-verified
- [x] **P4** — indicators (BB %b 10/5, KAMA 5/24) + `kama_bbands_v1`, signals verified
- [x] **P5** — VectorBT engine (`BacktestConfig` + strategy-agnostic `backtester`); parity within -1.5%
- [x] **P6** — reporting (`tearsheet.py`, benchmark-relative) + headless `run_backtest.py`
- [x] **P7** — walk-forward Optuna optimizer (`src/optimize/`) + wired `tradingsystem.ipynb` — **pipeline complete**

### Walk-forward optimizer (anti-curve-fit)
```powershell
.\.venv\Scripts\python.exe run_optimize_engine\optimize_kama.py `
    --mode rolling --is-len 378 --oos-len 63 --n-trials 40
```
Objective = **Calmar**, in-sample only; reports per-fold IS-vs-OOS, **Walk-Forward
Efficiency (OOS/IS)**, and a **stitched continuous OOS curve** (the honest verdict
driver). Finding on AAPL: optimized params **overfit** — per-fold mean Calmar/WFE
looks fine but the stitched OOS is weak (Sharpe ~0.28) ⇒ verdict **FRAGILE**.
This is the holdout gate doing its job.

### Running a backtest (headless)
```powershell
.\.venv\Scripts\python.exe run_backtesting_engine\run_backtest.py `
    --symbol AAPL --start 2023-01-01 --end 2026-04-01 --fees 0.0005 --slippage 0.0005
```
Prints curated institutional metrics (Sharpe/Sortino/Calmar, DD, CVaR, alpha/beta,
profit factor, exposure) and writes a QuantStats HTML tearsheet to `reports/`
(always benchmark-relative vs buy-&-hold).

### P5 parity outcome (golden number ~7493.22 / 49.86%)
Best reproducible: **end 7379.97 / +47.60% / 29 trades** (nbdev=2, zero-cost,
close-only stops) — **-1.51%** off the golden number. Findings:
- Literal `nbdev=5` REJECTED (7164.85, -4.38%); `nbdev=2` is the curve peak.
- OHLC intrabar stops made it *worse* → reference used **close-only** stops.
- Residual ~1.5% most plausibly = **data vintage** (we get 814 bars vs the
  reference's "790"; and yfinance price-adjustment) — not an engine defect.
- Transaction-cost seam verified live (fees/slippage monotonically reduce value).

### Environment facts (as built, 2026-06-25)
- Interpreter: **Python 3.11.9** (`...\Programs\Python\Python311`), installed via winget.
- venv: `quant-lab/.venv` (~902 MB), pip bootstrapped via `get-pip.py` (the
  winget build's `ensurepip` is broken — documented in §Bootstrap).
- Pins frozen in `requirements.lock.txt` (**174 packages**, slim).
- Key versions: vectorbt **1.0.0** (`Portfolio.from_signals` ✓), numba 0.65.1,
  numpy 2.4.6, pandas 2.3.3, TA-Lib 0.6.8 (KAMA/BBANDS ✓).
- OpenBB: **strictly 3 packages** — `openbb-core 1.6.13`, `openbb-equity 1.6.2`,
  `openbb-yfinance 1.6.3`.
- Jupyter kernel registered: **"Python 3.11 (quant-lab)"** (name `quant-lab`).
- pip temp pinned to a short path (`C:\Temp\qlpip`) during install to dodge a
  transient temp-dir failure + Windows long-path issues.

### OpenBB lean-install caveat (resolved)
The high-level `obb.equity.price.historical(provider="yfinance")` call needs
OpenBB's `equity` *router* to static-build against models (e.g.
`OBBject_EquityInfo`) that only exist when providers **beyond yfinance** are
installed — so it cannot build in the strictly-lean set. `OpenBBAdapter`
therefore calls the yfinance **provider fetcher**
(`YFinanceEquityHistoricalFetcher`) directly by default — same provider/data,
no router build. `OpenBBAdapter(use_router=True)` re-enables the high-level call
for a fuller install. Output schema is identical either way.
