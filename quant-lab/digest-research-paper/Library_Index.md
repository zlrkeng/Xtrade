---
title: "Alpha Library — Master Index"
tags:
  - library/index
  - status/living
created: 2026-06-25
---

# 📚 Alpha Library — Master Index

Curated, **one-by-one** deep digests of the research in `digest-research-paper/`.
Every entry is a wikilink to a full digest carrying strict YAML taxonomy
(`strategy_type/` · `asset_class/` · `market_regime/` · `math_model/`).
**Legend:** ✅ digested · 🕒 queued (not yet read).

> Protocol: strict one-by-one, deep mathematical read, **no batch summaries.**
> Digested so far: **5** entries (3 full digests + 1 ML reference + 1 off-topic stub).

---

## 🧮 Portfolio Construction & Stochastic Portfolio Theory
- ✅ [[Consumption-Investment Problem in Rank-Based Models]] — rank-based Merton
  problem; HJB with Neumann boundary conditions + verification theorem; explicit
  "rank-Merton" portfolios incl. the open-market (top-N) case.
  `equities` · `stochastic_control` · **Verdict: foundational theory, not
  directly tradable (frictionless; SPT-stationarity assumption).**

## 📈 Momentum & Trend (trading)
- ✅ [[Momentum Strategies Across Asset Classes (JPM Kolanovic)]] — J.P. Morgan
  cross-asset trend-following framework: Absolute (time-series) vs Relative
  (cross-sectional) momentum, lookback/rebalance/cost trade-offs, inverse-vol
  sizing, stop-loss + Value/Reversion turning-point hedge. **Most actionable to
  date; directly extends [[strategy_kama_bbands_v1]].** `tradability/live_ready`.
- ✅ [[Slow Momentum with Fast Reversion (Wood Zohren)]] — Oxford-Man: LSTM Deep
  Momentum Network + **Gaussian-Process changepoint detection** to balance slow
  momentum vs fast reversion at turning points. *The rigorous version of our
  falsified kama_bbands_v2.* `tradability/needs_data` (multi-asset futures + ML
  stack); portable nugget = the **GP-CPD severity score as a regime filter**.
- 🕒 Constructing Time-Series Momentum Portfolios with Deep Multi-Task Learning  *(`3.2`)*

## ⚙️ ML Methods & Optimization — reference only, **NOT strategies**
- ✅ [[Continuous Time Analysis of Momentum Methods]] — 🚩 *mis-named:* "momentum"
  = optimizer momentum (Heavy-Ball / Nesterov for NN training), **not** price
  momentum. ODE/modified-equation analysis. `tradability/not_applicable`.
  **Verdict: zero trading content; ML-toolchain reference only.**

## 🛡️ Robust Optimization & Portfolio Risk  *(queued)*
- 🕒 (Non-Parametric) Bootstrap Robust Optimization for Portfolios & Trading Strategies  *(`1.5`)*

## 🚫 Off-topic / mislabeled — stubs (NOT trading, no full digest)
- 🚩 **`1.4Fast and Slow Momentum Strategies.pdf`** → actually *"Quantum–Classical
  Separation in Bounded-Resource Tasks from Measurement Contextuality"* (Google
  Quantum AI, arXiv:2512.02284 [quant-ph]). Quantum-physics paper, filename is a
  total mislabel. `tradability/not_applicable`. No digest.

## 🕯️ Price Action / Smart Money Concepts — practitioner tier  *(queued)*
- 🕒 ~46 retail trading guides (order blocks, FVG, liquidity sweeps, market
  structure). Lower rigor; to be triaged for any falsifiable, codifiable rules.

---

### How to use this index
Filter by tag for instant retrieval, e.g. find all `math_model/stochastic_control`
or every `strategy_type/momentum` digest. New digests are filed under the heading
matching their primary `strategy_type` and cross-linked via `links:` in the
frontmatter.
