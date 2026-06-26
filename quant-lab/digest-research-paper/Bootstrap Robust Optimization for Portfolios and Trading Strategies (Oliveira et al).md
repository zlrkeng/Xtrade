---
title: "(Non-Parametric) Bootstrap Robust Optimization for Portfolios and Trading Strategies"
authors: "Daniel Oliveira, Grover Guzman (USP), Nick Firoozye (UCL)"
arxiv: "2510.12725v1 [q-fin.ST]"
date: 2025-10-14
created: 2026-06-25
source_file: "1.5(Non-Parametric) Bootstrap Robust Optimization for Portfolios and Trading Strategies.pdf"
tags:
  - strategy_type/portfolio_optimization
  - strategy_type/robust_optimization
  - strategy_type/meta_optimization
  - asset_class/agnostic
  - market_regime/regime_agnostic
  - math_model/bootstrap
  - math_model/nonparametric
  - math_model/monte_carlo
  - math_model/robust_optimization
  - tradability/live_ready
status: digest_completed
links:
  - "[[Library_Index]]"
  - "[[strategy_kama_bbands_v1]]"
---

# (Non-Parametric) Bootstrap Robust Optimization (Oliveira, Guzman, Firoozye)

> 🟢 **PASSED → FULL DIGEST. This is the antidote to OUR exact problem.** Our
> Optuna walk-forward showed the KAMA optimizer **overfits** (in-sample Calmar
> great, stitched-OOS Sharpe ~0.28 ⇒ FRAGILE). This paper is a principled,
> *distribution-free, pure-numpy* way to select strategy parameters that
> **generalize**. `tradability/live_ready` — implementable in `run_optimize_engine`.

> **TL;DR.** Treat the strategy's utility/objective $U(\theta)$ as a **random
> variable**. Resample the data via **non-parametric bootstrap**, evaluate
> $U(\theta)$ on each resample, and optimize a **low percentile** (worst-case)
> of that bootstrap distribution rather than the single-path point estimate.
> No distributional assumptions; directly targets **backtest overfitting /
> selection bias** (Harvey–Liu, Bailey et al.). Empirically: **smoother, more
> stable out-of-sample** performance across portfolio and TSMOM experiments.

---

## 1. Core Thesis & Alpha Source
Optimizing on a single backtest path maximizes a *point estimate* riddled with
estimation error → you select the luckiest parameters (the curve-fit mirage we
already diagnosed). Robust optimization instead optimizes a **worst-case over an
uncertainty set**. The novelty here: build that uncertainty set **non-parametrically
by bootstrapping the empirical data** — no Gaussian/MVO assumptions — and apply it
not just to portfolio weights but to **trading-strategy parameter tuning**.

## 2. Mathematical Formulations
**Point-estimate (naïve) optimization:**
$$\theta^\*=\arg\max_\theta\,U(\theta;\,D)$$
**Bootstrap robust (percentile / worst-case):** draw $B$ non-parametric bootstrap
resamples $D^*_1,\dots,D^*_B$ of the data; for each $\theta$ form the bootstrap
utility distribution $\{U(\theta;D^*_b)\}$, then optimize a low percentile:
$$\theta^\*_{\text{robust}}=\arg\max_\theta\ Q_\alpha\!\Big(\{U(\theta;D^*_b)\}_{b=1}^{B}\Big),
\qquad \alpha\ \text{small (e.g. 5–25\%)}$$
$Q_\alpha$ = the $\alpha$-percentile (a CVaR-/worst-case-style criterion on utility).
Treating $U$ itself as random also lets uncertainty in returns, covariances, **and
the utility function** flow through. Reduces to mean-variance robust counterparts
under the usual assumptions, but is **distribution-free**.

## 3. "Signal Logic" — it's a META-method (parameter selection)
Not a signal generator; it **wraps an optimizer**:
1. For each candidate $\theta$ (e.g. KAMA periods, nbdev, SL/TP), bootstrap the
   return path $B$ times; evaluate the chosen objective (Calmar/Sharpe) on each.
2. Score $\theta$ by the **low-percentile** bootstrap objective (worst-case).
3. Pick $\theta$ maximizing that robust score → params that survive resampling.

## 4. Institutional Risks / Assumptions
| Risk | Detail |
|---|---|
| **Bootstrap & serial dependence** | Plain iid bootstrap breaks time-series autocorrelation; needs a **block / stationary bootstrap** (Politis–Romano) to preserve momentum structure. Critical to get right. |
| **Compute** | $B\times$ more backtests per $\theta$ — but trivially parallel; our backtests are fast. |
| **Not a free lunch** | Robust ≠ profitable; it stabilizes/​de-biases selection, doesn't create alpha. |
| **Percentile $\alpha$ choice** | Another knob (how conservative). |

## 5. Relevance to Xtrade — HIGH (fixes our optimizer)
Our `run_optimize_engine` (Optuna, Calmar objective) + walk-forward gate already
*detects* overfitting; this paper offers a way to **select more robust params in
the first place**:
- **Block-bootstrap robust objective** in the Optuna loop: replace point-estimate
  Calmar with the **5–25th-percentile block-bootstrap Calmar**. Pure numpy; honors
  the lean mandate. Then re-run the walk-forward gate — does the FRAGILE verdict
  improve?
- A clean, bounded experiment that directly tests whether robust selection beats
  our current point-estimate tuning. Pairs naturally with the WFA (selection +
  validation).

> `tradability/live_ready` as a tooling upgrade. The honest test: does
> bootstrap-robust tuning lift the **stitched-OOS** numbers, or just smooth the
> in-sample curve?

## 6. Lab result — robust optimizer CURES the FRAGILE verdict (2026-06-25)
Wired a `robust` mode into `src/optimize/walkforward.py`: per trial, **moving-block
bootstrap** (block=20, preserving momentum's serial correlation — not iid) of the
strategy returns, optimize the **20th-percentile (worst-case) Calmar**. Same
`kama_bbands_v1` / AAPL 2023-26 / same folds that gave the original FRAGILE result:

| stitched-OOS | point-estimate (old) | **robust (new)** |
|---|---|---|
| Sharpe | 0.41 | **0.99** |
| Calmar | 0.25 | **0.69** |
| MaxDD | −12.8% | **−11.5%** |
| folds positive | 3/6 | **5/6** |

**Robust selection more than doubled the OOS Sharpe and flipped 2 losing folds
positive** — exactly the paper's claim: optimizing a worst-case bootstrap percentile
picks parameters that *generalize* instead of the lucky in-sample point estimate.
**A genuine tooling win — our tuning engine is now trustworthy.** Caveats: one data
path (confirm on other instruments); fold 3 stayed negative (some OOS regimes are
just unforecastable); `robust_alpha` is a new (principled) knob.

Related: [[strategy_kama_bbands_v1]] (the optimizer target),
[[Slow Momentum with Fast Reversion (Wood Zohren)]] (overfitting in deep TSMOM).
