---
title: "Slow Momentum with Fast Reversion: A Trading Strategy Using Deep Learning and Changepoint Detection"
authors: "Kieran Wood, Stephen Roberts, Stefan Zohren (Oxford-Man Institute of Quantitative Finance)"
arxiv: "2105.13727v3 [stat.ML]"
date: 2021-12-20
created: 2026-06-25
source_file: "1.3Fast and Slow Momentum Strategies.pdf"
tags:
  - strategy_type/momentum
  - strategy_type/time_series_momentum
  - strategy_type/mean_reversion
  - strategy_type/trend_following
  - strategy_type/deep_learning
  - asset_class/futures
  - asset_class/multi_asset
  - asset_class/commodities
  - market_regime/regime_change
  - market_regime/turning_points
  - market_regime/trending
  - market_regime/mean_reverting
  - math_model/gaussian_process
  - math_model/changepoint_detection
  - math_model/lstm
  - math_model/bayesian
  - math_model/deep_learning
  - tradability/needs_data
status: digest_completed
links:
  - "[[Library_Index]]"
  - "[[Momentum Strategies Across Asset Classes (JPM Kolanovic)]]"
  - "[[strategy_kama_bbands_v1]]"
---

# Slow Momentum with Fast Reversion (Deep Learning + Changepoint Detection)

> 🟢 **PASSED TRIAGE → FULL DIGEST.** (Filename "Fast and Slow Momentum
> Strategies" is wrong; real title above.) This is the **sophisticated,
> data-driven version of exactly the turning-point hedge we hand-rolled and
> falsified in [[strategy_kama_bbands_v1]]'s v2.** Highly relevant — but
> `tradability/needs_data`: needs a multi-asset futures panel + deep-learning
> infrastructure we don't have.

> **TL;DR.** Time-series momentum (TSMOM) gets wrecked at **momentum turning
> points** (e.g. 2020 crash). The authors take a **Deep Momentum Network** (an
> LSTM that directly maximises the strategy's **Sharpe ratio**, jointly learning
> trend + position size) and add an **online Gaussian-Process Changepoint
> Detection (CPD)** module that emits a changepoint **location + severity score**.
> Fed those signals, the LSTM learns to **balance slow momentum (persist trends)
> against fast mean-reversion (flip on localised moves)** in a data-driven way.
> 1995–2020 backtest: **+1/3 Sharpe** from the CPD module overall, **+2/3 over
> 2015–2020** (when classic momentum was decaying from factor crowding).

---

## 1. Core Thesis & Alpha Source
Slow (≈12-month) momentum captures durable trends but reacts too late at
reversals; fast (≈1-month) signals react quickly but are noisy. Following the
"fast & slow" regime taxonomy: **Bull** (both signals long), **Bear** (both
short), **Correction** (slow long / fast short) and **Rebound** (slow short /
fast long) — the latter two being **mean-reversion** regimes. The edge: a model
that *knows which regime it is in* can harvest the persistent trend AND the
short-horizon reversion, instead of being whipsawed at turning points. The CPD
**severity score** quantifies "how much disequilibrium right now," letting the
model respond proportionally rather than via a hard threshold.

## 2. Mathematical Formulations

**Returns & standardisation** (per asset $i$, over CPD window of length $l$):
$$r_{t}=\frac{p_t-p_{t-1}}{p_{t-1}},\qquad
\hat r_t=\frac{r_t-\mathbb E_{\mathcal T}[r_t]}{\sqrt{\operatorname{Var}_{\mathcal T}[r_t]}}$$

**GP regression for CPD** with a **Matérn-3/2** kernel (good for non-smooth
financial series):
$$\hat r_t=f(t)+\varepsilon,\quad f\sim\mathcal{GP}(0,k),\ \varepsilon\sim\mathcal N(0,\sigma_n^2)$$
$$k(x,x')=h^2\Big(1+\tfrac{\sqrt3\,|x-x'|}{\lambda}\Big)\exp\!\Big(-\tfrac{\sqrt3\,|x-x'|}{\lambda}\Big),
\quad \theta=(\lambda,h,\sigma_n)$$
Marginal $p(\hat r\mid\theta)=\mathcal N(0,V)$, $V=K+\sigma_n^2 I$. Hyperparameters
by **type-II MLE** (minimise negative log-marginal-likelihood, via L-BFGS-B):
$$\text{nlml}=\tfrac12\hat r^\top V^{-1}\hat r+\tfrac12\log|V|+\tfrac{l+1}{2}\log 2\pi$$

**Changepoint score.** Fit a **ChangePoints kernel** (two sub-kernels joined by a
sigmoid at location $c$ with steepness $s$) and compare its fit to a single
stationary GP. The **severity score** $\in[0,1]$ is derived from the
likelihood improvement of the changepoint model over the stationary one; the
location $c$ marks *when* the regime broke.

**Deep Momentum Network (position sizing).** An LSTM maps features (multi-scale
normalised returns / MACD-style trend signals **+ the CPD location & severity**)
to a position $z_t\in[-1,1]$, trained to **maximise Sharpe** (loss $=-\,$Sharpe).
Positions are **volatility-scaled** to a target:
$$R_t \;=\; z_{t-1}\,\frac{\sigma_{\text{tgt}}}{\sigma_{t-1}}\,r_t$$
The CPD lookback window (LBW) is a structural hyperparameter tuned in the outer loop.

## 3. Concrete Signal Logic (positioning, not discrete entry/exit)
- **Position:** continuous $z_t\in[-1,1]$ from the LSTM; vol-scaled to $\sigma_{\text{tgt}}$.
- **Regime response:** high CPD severity ⇒ model leans into **fast reversion**
  (flip, then flip back) near turning points; low severity ⇒ **slow momentum**
  dominates. Learned, not thresholded.
- **Risk:** volatility targeting is intrinsic; diversified across ~50 futures.

## 4. Institutional Risks / Assumptions
| Risk | Detail |
|---|---|
| **ML + data infrastructure** | LSTM (TensorFlow/PyTorch) + GP CPD (GPflow) + ~25y of ~50 continuous futures. Heavy; not single-asset. |
| **Overfitting** | Deep nets on noisy finance data; mitigated by direct-Sharpe training + walk-forward, but LBW is "the most sensitive design choice." |
| **Online CPD latency** | Must run GP fits per asset per step in real time — compute-intensive. |
| **Factor crowding** | The very decay it mitigates; an arms race, not a permanent edge. |
| **Regime label leakage** | Severity scoring must be strictly causal/online to avoid look-ahead. |

## 5. Relevance to Xtrade — conceptually HIGH, operationally gated
This is **the rigorous version of our falsified `kama_bbands_v2`.** We used a crude
**Efficiency-Ratio hard gate** to switch momentum⇄reversion and it failed (the
detector didn't actually catch AAPL's turning points; the reversion sleeve caught
falling knives). This paper's lesson: **the turning-point *detector* is the crux**,
and a **GP-changepoint severity score** is a far more principled detector than ER.

- **Not `live_ready`:** needs multi-asset futures + an LSTM stack we don't have.
- **The portable nugget (single-asset, no LSTM required):** lift *only* the
  **GP-CPD severity score** as a **regime filter** to replace our ER gate — a
  causal "disequilibrium" detector that de-risks KAMA near genuine changepoints.
  That is a concrete, bounded experiment (GPflow is already... not in our lean
  env — would add `gpflow`/`tensorflow`; weigh against the lean mandate). A
  lighter proxy: a Bayesian-online-changepoint (BOCPD) detector without GPs.

## 6. Lab experiment — BOCPD regime filter (FALSIFIED, 2026-06-25)
Built the portable nugget: a pure-numpy/scipy **BOCPD** detector
(`src/indicators/bocpd.py`; Normal-Gamma / Student-t, constant hazard; severity =
P(run-length ≤ w)) + `kama_bocpd_v3` = KAMA momentum gated/de-risked by it (NO
reversion sleeve). Tested vs v1 on AAPL 2021-26 (bear-inclusive):

| | Return | Sharpe | Calmar | MaxDD |
|---|---|---|---|---|
| KAMA v1 | **+38.9%** | **0.70** | **0.43** | **−15.2%** |
| kama_bocpd_v3 | +27.7% | 0.57 | 0.29 | −16.3% |

**Dominated; drawdown NOT reduced.** The detector is validated (spikes at real
regime changes) — so this is *not* a "bad detector" failure. The **overlay** fails
structurally: (1) **causal detection lags** the break ⇒ exits lock in losses and
miss the recovery; (2) **redundancy** — KAMA is already adaptive and we already run
a 3·StdDev trailing stop; (3) **single-asset long-flat** ⇒ a filter can only cut
exposure, trimming return on an up-drifting name. **The turning-point overlay is
now closed for single-asset KAMA (2 detectors, 3 variants, all fail).** Wood/Zohren's
edge genuinely needs the cross-asset / long-short context (`needs_data`). The BOCPD
module is kept as validated, reusable infra.

Related: [[Momentum Strategies Across Asset Classes (JPM Kolanovic)]] (the
"fast & slow" regime taxonomy originates in that literature),
[[Constructing Time-Series Momentum Portfolios with Deep Multi-Task Learning]] (queued, `3.2`).
