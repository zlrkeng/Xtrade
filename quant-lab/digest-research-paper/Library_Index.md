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
> Digested so far: **12** entries (6 full digests + 6 stubs). Academic tier fully
> triaged — it is a **momentum library**; no mean-reversion/vol/microstructure/carry
> strategy paper found in `1.x`/`3.x`.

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
- ✅ [[Improving TSMOM - Volatility Estimators and Trading Signals (Baltas Kosowski)]]
  — UBS/Imperial: range-based **Yang–Zhang volatility** + a **linear-trend
  t-statistic ("sparse") signal**. In-sample cost-crossover looked like an edge,
  but **robust walk-forward OVERTURNED it** — the sparse signal is too few-trade
  to generalize single-asset (KAMA wins net OOS at both low & high cost).
  `tradability/needs_data` (cost edge needs cross-asset breadth). Salvage:
  **Yang–Zhang vol is a `live_ready` reusable win.** (Digest §7.)
- ✅ [[Constructing TSMOM Portfolios with Deep Multi-Task Learning (Ong Herremans)]]
  — SUTD: multi-task net jointly learns positions + volatility forecasting.
  `tradability/needs_data` (ML + multi-asset); its non-ML lesson = the Baltas–
  Kosowski vol-estimator point.

## ⚙️ ML Methods & Optimization — reference only, **NOT strategies**
- ✅ [[Continuous Time Analysis of Momentum Methods]] — 🚩 *mis-named:* "momentum"
  = optimizer momentum (Heavy-Ball / Nesterov for NN training), **not** price
  momentum. ODE/modified-equation analysis. `tradability/not_applicable`.
  **Verdict: zero trading content; ML-toolchain reference only.**

## 🛡️ Robust Optimization & Portfolio Risk
- ✅ [[Bootstrap Robust Optimization for Portfolios and Trading Strategies (Oliveira et al)]]
  — USP/UCL: non-parametric **bootstrap** of the objective ⇒ optimize a
  worst-case **percentile** of utility for params that *generalize*. **The
  antidote to our Optuna-overfits / FRAGILE-WFA problem.** `tradability/live_ready`.

## 🚫 Off-topic / mislabeled — stubs (NOT trading, no full digest)
- 🚩 **`1.4Fast and Slow Momentum Strategies.pdf`** → actually *"Quantum–Classical
  Separation in Bounded-Resource Tasks from Measurement Contextuality"* (Google
  Quantum AI, arXiv:2512.02284 [quant-ph]). Quantum-physics paper, filename is a
  total mislabel. `tradability/not_applicable`. No digest.

## 🔁 Stubbed — momentum/ML retreads & pure theory (no full digest)
- 🔁 **`1.6.pdf`** "Deep Reinforcement Learning for Trading" (Zhang/Zohren/Roberts,
  Oxford 2019) — RL learns trend-following positions on 50 futures vs TS-momentum.
  Momentum-flavored + RL infra. `tradability/needs_data`.
- 🔁 **`1.7.pdf`** "NoxTrader: LSTM Stock Return **Momentum** Prediction" — LSTM
  momentum; overfit-flavored claims (−60%→325% "via filtering"). `tradability/needs_data`.
- 🔁 **`3.1.pdf`** "Dissecting Momentum: We Need to Go Deeper" (Borisenko 2019) —
  deep-learning cross-sectional **momentum** on US equities. `tradability/needs_data`.
- 📐 **`98.pdf`** *Annals of Applied Probability* (journal issue) — pure math-stats
  theory (rough-vol CLTs, Hawkes self-excited, random-matrix). Not a strategy;
  `tradability/theoretical`. *(Contains rough-vol / Hawkes ideas worth mining IF we
  ever pursue a volatility/microstructure paradigm.)*

## 🕯️ Price Action / Smart Money Concepts — practitioner tier
- ✅ **Liquidity Sweep / Stop-Hunt Reversal** (codified from guides 28/38) →
  `liquidity_sweep_v1`. **FALSIFIED & robustly anti-predictive** on EURUSD daily
  (robust-WFA OOS Sharpe −1.75, 0/7 folds). The retail reversal narrative is
  *backwards* — price CONTINUES through sweeps; the inverse is +2.06 Sharpe gross
  but cost-eaten (~0 net @20bp). Net-untradeable on daily FX. *(SMC sweeps are an
  intraday concept — daily isn't their habitat; intraday data needed for a fair test.)*
- 🕒 ~45 remaining retail guides (order blocks, FVG, market structure). Lower rigor.

---

### How to use this index
Filter by tag for instant retrieval, e.g. find all `math_model/stochastic_control`
or every `strategy_type/momentum` digest. New digests are filed under the heading
matching their primary `strategy_type` and cross-linked via `links:` in the
frontmatter.
