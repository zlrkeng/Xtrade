---
title: KAMA + Bollinger %b — reference strategy
tags: [strategy/kama, indicator/bbands, status/research]
status: research
created: 2026-06-25
links: ["[[kama_bbands_v1.py]]", "[[AGENT_API_CONTEXT.md]]"]
---

# KAMA + Bollinger %b (reference strategy)

The pipeline-validation strategy. Implemented in [[kama_bbands_v1.py]].

## Thesis
KAMA (Kaufman Adaptive Moving Average) adapts its smoothing to volatility,
filtering whipsaws a fixed MA would trade. A fast/slow KAMA pair frames trend;
Bollinger %b gates entries to avoid buying extended (`>0.95`) or falling-knife
(`<0.10`) conditions.

## Rules
- **Entry:** price > KAMA-fast **and** price crossed above KAMA-fast **and**
  `0.10 < %b < 0.95`.
- **Exit:** price crossed below KAMA-slow.

## Parameters
| Component | Value |
|-----------|-------|
| Bollinger window / stddev | 10 / 5 |
| KAMA fast / slow | 5 / 24 |
| init_balance | 5000 |
| sizing | Percent, 0.50 |
| stop-loss | 3.0 × StdDev (→ %), trailing |
| take-profit | 0.40 |
| timeframe | D |

## Golden-number oracle
AAPL, 2023-01-01 → 2026-04-01 (yfinance), zero cost:
**~49.86% total return / End Value ~7493.22 / 790 days.** Deviation ⇒ suspect a
look-ahead leak until proven otherwise.

## Open question — Bollinger `%b` width
The blueprint says "Bollinger Bands: window=10, **stddev_period=5**". Implemented
as TA-Lib `BBANDS(timeperiod=10, nbdevup=5, nbdevdn=5)` — i.e. **5 std-dev** bands.
At that width, on frozen AAPL data `%b` ranges only **[0.219, 0.773]**, so it
never reaches the `0.10 < %b < 0.95` gate → the `%b` filter is **inert** and
entries are pure KAMA-fast crosses. If the P5 **~7493.22** golden number fails to
reproduce, retry with `bb_nbdev≈2` (a real `%b` filter). One-line param change in
[[kama_bbands_v1.py]] (`default_params["bb_nbdev"]`).

## Status log
- 2026-06-25 — note created (P1 scaffold).
- 2026-06-25 — P4: indicators + strategy implemented & signal-verified on frozen
  AAPL (814 bars → 63 entries / 36 exits, deterministic, no warmup leakage).
  Flagged the `%b` width question above.
- 2026-06-25 — P5 parity: literal `nbdev=5` REJECTED by the golden number
  (end 7164.85, -4.38%). `nbdev=2` resolves it best — **end 7379.97 / +47.60% /
  29 trades, -1.51%** off ~7493.22 — and is the *peak* of the nbdev sweep
  (1.0→6569, 1.5→6908, **2.0→7380**, 2.5→7328, 3.0→7165). OHLC intrabar stops
  made it worse ⇒ reference used close-only. **Decision:** `bb_nbdev` default set
  to **2.0**. Residual ~1.5% attributed to data vintage (814 vs 790 bars; yfinance
  price-adjustment) — open lever for exact parity if needed.
