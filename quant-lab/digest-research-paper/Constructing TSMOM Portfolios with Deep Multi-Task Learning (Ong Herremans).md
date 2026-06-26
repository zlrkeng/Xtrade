---
title: "Constructing Time-Series Momentum Portfolios with Deep Multi-Task Learning"
authors: "Joel Ong, Dorien Herremans (Singapore University of Technology and Design)"
arxiv: "2306.13661v1 [q-fin.CP]"
venue: "Expert Systems with Applications (2023)"
date: 2023-06-08
created: 2026-06-25
source_file: "3.2Constructing Time-Series Momentum Portfolios with Deep Multi-Task Learning.pdf"
tags:
  - strategy_type/momentum
  - strategy_type/time_series_momentum
  - strategy_type/deep_learning
  - asset_class/futures
  - asset_class/multi_asset
  - market_regime/trending
  - market_regime/crisis_alpha
  - math_model/deep_learning
  - math_model/multi_task_learning
  - math_model/neural_network
  - math_model/volatility_estimation
  - tradability/needs_data
status: digest_completed
links:
  - "[[Library_Index]]"
  - "[[Improving TSMOM - Volatility Estimators and Trading Signals (Baltas Kosowski)]]"
  - "[[Slow Momentum with Fast Reversion (Wood Zohren)]]"
---

# Constructing TSMOM Portfolios with Deep Multi-Task Learning (Ong–Herremans)

> 🟡 **PASSED → FULL DIGEST, but `needs_data`/ML.** Genuine TSMOM strategy, yet
> deep-learning + multi-asset futures — same operational gate as Wood/Zohren.
> Its *non-ML, single-asset* lesson is delivered far more cheaply by
> [[Improving TSMOM - Volatility Estimators and Trading Signals (Baltas Kosowski)]].

> **TL;DR.** Existing TSMOM treats the **momentum signal** and the **volatility
> estimator** as independent. This paper uses **Multi-Task Learning (MTL)**: one
> deep net **jointly** learns portfolio construction *and* auxiliary tasks —
> forecasting realized volatility under several estimators. Joint learning of the
> coupled (signal, vol) problem improves results; on continuous futures 2000–2020
> it beats existing TSMOM **even after 3 bp costs**, and the auxiliary tasks
> demonstrably boost performance.

---

## 1. Core Thesis & Alpha Source
The edge is an **architectural** one: TSMOM performance depends on *both* signal
quality and vol-estimator efficacy, and these are **not independent**. MTL shares
representation across the position-sizing task and vol-forecasting auxiliary tasks,
improving **generalization** (the classic MTL inductive-bias benefit). It directly
operationalizes Baltas–Kosowski's "the vol estimator matters" inside a learned model.

## 2. Mathematical Formulations (summary — ML architecture)
- **Main task:** learn positions $z_t\in[-1,1]$ maximizing a finance objective
  (Sharpe), with vol-scaled returns $R_t=z_{t-1}\frac{\sigma_{\text{tgt}}}{\sigma_{t-1}}r_t$
  (the Lim–Zohren Deep Momentum Network framework).
- **Auxiliary tasks:** forecast realized volatility under multiple estimators
  (return-based, range-based) — shared lower layers, task-specific heads.
- **MTL loss:** weighted sum $\mathcal L=\mathcal L_{\text{portfolio}}+\sum_k \lambda_k\,\mathcal L_{\text{vol},k}$
  (task weights $\lambda_k$, optionally learned via uncertainty weighting).
- Builds on DMN (Lim et al. 2019) and the Momentum Transformer (Wood et al. 2021).

## 3. Signal Logic
Continuous learned position $z_t$, vol-scaled; no discrete entry/exit. Same
positioning paradigm as [[Slow Momentum with Fast Reversion (Wood Zohren)]].

## 4. Institutional Risks / Assumptions
- **ML + data infrastructure** (TensorFlow/PyTorch; ~88 continuous futures, 20y) —
  violates our lean mandate and single-asset scope.
- **MTL task-weighting** is delicate; auxiliary-task choice is a design surface.
- **Overfitting** — deep net on finance data; mitigated by direct-objective
  training + the MTL regularization effect, but not eliminated.

## 5. Relevance to Xtrade — LOW (operationally), MEDIUM (conceptually)
- **Not actionable in our lean single-asset lab** (`needs_data` + ML stack).
- **Portable insight:** the *coupling of signal and volatility estimator* — which
  we can exploit **without** any neural net via the Yang–Zhang range estimator
  from [[Improving TSMOM - Volatility Estimators and Trading Signals (Baltas Kosowski)]].
  This paper is the expensive ML route to the same insight; Baltas–Kosowski is the
  cheap one we should actually build.
- **File as a forward reference** for if/when we ever justify an ML pillar.
