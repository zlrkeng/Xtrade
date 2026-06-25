---
title: Agent API Context — stable contracts of src/
tags: [lab/governance, ai/contract, status/scaffold]
status: scaffold
created: 2026-06-25
links: ["[[README.md]]", "[[GEMINI.md]]"]
---

# Agent API Context

The stable contracts an agent (or human) programs against. Bodies are
implemented in P3+; this file defines the *seams* so the lab stays modular.

## 1. Data layer — `src/data/` (source-agnostic)
A `DataAdapter` returns a **clean OHLC(V) DataFrame** whose schema is
**column-matched to the Production `DataSource` contract**
(`xtrade/engineering/datasource.py`): `time, open, high, low, close,
tick_volume`, sorted oldest→newest, DatetimeIndex-friendly.

- `OpenBBAdapter` — Steps 1–2: `obb.equity.price.historical(...)`, provider
  `yfinance`. Snapshots the pull to `data/` for determinism.
- `MT5CsvAdapter` — **seam (stub)**: later emits byte-identical columns from
  live MT5 historical CSVs, killing live-vs-sim drift *by construction*.

Swapping adapters must require **zero** downstream changes.

## 2. Indicators — `src/indicators/talib_wrappers.py`
Thin, reusable TA-Lib wrappers. Reference set: Bollinger Bands `%b`
(`bb_percent_b`), KAMA fast, KAMA slow.

## 3. Strategy seam — `src/strategies/` ✅ (P4)
```
strat = build_strategy("kama_bbands_v1", params)   # params bound at construction
sigs  = strat.generate_signals(df) -> SignalSet
```
`SignalSet`: `entries`, `exits` (bool Series, index-aligned to `df`) + optional
per-bar `sl_stop` / `tp_stop` / `size` (filled by the P5 risk layer, NOT the
strategy) + `meta` (holds `indicators` frame incl. `stddev`, and resolved
`params`). Strategies self-register via `@register("<name>")`; importing
`src.strategies` registers the bundled ones. The engine never imports a concrete
strategy. Crossover primitives: `crossed_above` / `crossed_below` in
`strategies/base.py`. Indicators in `indicators/talib_wrappers.py`
(`kama`, `bbands`, `bbands_percent_b`, `stddev`).

## 4. Engine — `src/engine/`
- `BacktestConfig` — Step 5 knobs: `init_cash`, `size`/`size_type`, `fees`
  (commission), `slippage`, `sl_stop`, `sl_trail`, `tp_stop`, `freq`.
- `backtester.run(signals, config)` — wraps `vbt.Portfolio.from_signals(...)`.
  **Strategy-agnostic.** Transaction costs (slippage + commission) are
  first-class config fields.

## 5. Reporting — `src/reporting/tearsheet.py`
quantstats tearsheet → `reports/` (gitignored).

## Parity oracle (definition of done for the pipeline)
Reference KAMA+BB on AAPL must reproduce **~49.86% total return /
End Value ~7493.22 / 790 days at zero cost**. Treat any deviation as a
look-ahead/leak bug until proven otherwise.
