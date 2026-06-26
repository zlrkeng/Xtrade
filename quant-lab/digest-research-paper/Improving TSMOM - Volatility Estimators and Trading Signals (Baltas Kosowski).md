---
title: "Improving Time-Series Momentum Strategies: The Role of Volatility Estimators and Trading Signals"
authors: "Akindynos-Nikolaos Baltas (UBS / Imperial), Robert Kosowski (Imperial College)"
venue: "Working paper (2013); 75 futures, 1974–2013"
date: 2013-07-30
created: 2026-06-25
source_file: "1.31.pdf"
tags:
  - strategy_type/momentum
  - strategy_type/time_series_momentum
  - strategy_type/trend_following
  - asset_class/futures
  - asset_class/multi_asset
  - asset_class/commodities
  - market_regime/trending
  - market_regime/crisis_alpha
  - math_model/time_series
  - math_model/volatility_estimation
  - math_model/linear_regression
  - math_model/basic_algebra
  - tradability/needs_data
status: digest_completed
links:
  - "[[Library_Index]]"
  - "[[Momentum Strategies Across Asset Classes (JPM Kolanovic)]]"
  - "[[strategy_kama_bbands_v1]]"
---

# Improving TSMOM: Volatility Estimators & Trading Signals (Baltas–Kosowski)

> 🟢 **PASSED → FULL DIGEST. The most directly-actionable single-asset paper yet.**
> Two concrete, *lean, non-ML* upgrades to our existing engine: a better
> **volatility estimator** (range-based Yang–Zhang) and a **turnover-slashing
> trend signal** (linear-trend t-statistic). `tradability/live_ready`.

> **TL;DR.** On 75 futures over 1974–2013, two design choices dominate net-of-cost
> TSMOM performance: (1) the **volatility estimator** — return-based stdev is
> noisy; **range-based** estimators (Parkinson, Garman–Klass, Rogers–Satchell,
> **Yang–Zhang**) are more efficient, improving net performance (small turnover
> effect); (2) the **trading signal** — the classic *sign-of-past-return* signal
> over-trades when there's no real trend; a **linear-trend fit with a significance
> test** ("sparse trading") **cuts turnover by ~⅔** with statistically
> indistinguishable Sharpe ⇒ dominates net of costs.

---

## 1. Core Thesis & Alpha Source
TSMOM = aggregate univariate trend bets, each **volatility-scaled** to constant
risk. Two often-ignored components drive *net* performance: how you **estimate
volatility** (for sizing) and how you **generate the trend signal** (for
turnover). Better vol estimation → cleaner risk targeting; smarter signal →
trade only on *real* trends → lower cost drag. The edge is **cost-efficiency**,
not a new return source.

## 2. Mathematical Formulations
**Vol-scaled TSMOM position** (target vol $\sigma_{\text{tgt}}$):
$$R^{\text{TSMOM}}_t=\sum_i s_{i,t}\,\frac{\sigma_{\text{tgt}}}{\sigma_{i,t}}\,r_{i,t+1},
\qquad s_{i,t}\in\{-1,0,+1\}$$

**Volatility estimators (range-based use daily OHLC).** Return-based:
$\hat\sigma^2=\frac1{n}\sum (r-\bar r)^2$ (noisy). Range-based are far more
efficient — e.g. **Yang–Zhang** combines overnight + open-to-close + the
drift-independent Rogers–Satchell term:
$$\sigma^2_{\text{YZ}}=\sigma^2_{\text{overnight}}+k\,\sigma^2_{\text{open-close}}+(1-k)\,\sigma^2_{\text{RS}}$$
**Yang–Zhang dominates**: most efficient, smallest bias vs realized variance,
lowest turnover, and computable from **daily OHLC only** (no intraday data).

**Trading signals.**
- *Classic (Moskowitz):* $s_t=\operatorname{sign}(r_{t-L\to t})$ — flips on noise.
- *Linear-trend / sparse (new):* regress price path on time over the lookback,
  $p_\tau=\alpha+\beta\tau+\varepsilon$; trade only on a **significant** trend:
$$s_t=\operatorname{sign}(\hat\beta)\cdot\mathbf 1\{\,|t\text{-stat}(\hat\beta)|>c\,\},\qquad
t\text{-stat}=\hat\beta/\operatorname{SE}(\hat\beta)$$
⇒ stays flat in trendless chop → **~⅔ less turnover**, ~same Sharpe.

## 3. Concrete Signal Logic (Entry / Exit / Risk)
- **Entry/position:** long if a *statistically significant* up-trend ($\hat\beta>0$,
  $|t|>c$); short if significant down-trend; **flat otherwise** (sparse trading).
- **Exit/rebalance:** when the trend loses significance or flips sign.
- **Risk:** vol-scale each position by $\sigma_{\text{tgt}}/\hat\sigma_{\text{YZ}}$.

## 4. Institutional Risks / Assumptions
| Risk | Detail |
|---|---|
| **Costs are the whole point** | The contribution is *net-of-cost*; gross Sharpes barely move. Realistic cost modeling is essential (we have the seam). |
| **Significance threshold $c$** | New knob → overfitting surface; validate OOS. |
| **Diversification** | Full strategy is 75 futures; crisis-alpha needs breadth. |
| **Regime** | Still a trend strategy: suffers in mean-reverting markets / turning points (cf. our falsified overlays). |

## 5. Relevance to Xtrade — HIGH (two lean, single-asset upgrades)
1. **Yang–Zhang range vol → better vol-targeting.** Our `jpm_ts_momentum_v1`
   and engine use return-based rolling std. YZ needs only OHLC (we have it),
   is more efficient, and cuts turnover. A pure-numpy `yang_zhang` estimator in
   `indicators/` is a bounded, lean add.
2. **Linear-trend t-stat "sparse" signal → fewer, better trades.** A new registry
   strategy `ts_trend_significance_v1`: position only on a significant linear
   trend. Directly attacks the over-trading we'd otherwise pay for, and is
   single-asset implementable today. Benchmark vs KAMA v1 **net of costs**.

> Both are `live_ready` for our lean stack (numpy/scipy, OHLC we already have).
> Validate any new threshold through the walk-forward OOS gate.

## 6. Lab result — `ts_trend_significance_v1` (CONFIRMED, conditional win, 2026-06-25)
Built `yang_zhang` vol (`indicators/volatility.py`) + `ts_trend_significance_v1`
(linear-trend t-stat sparse signal + YZ vol-targeting). Head-to-head vs KAMA v1 on
AAPL 2021-26, with realistic costs:

| | trades | gross Sharpe | net Sharpe (5bp) | cost drag |
|---|---|---|---|---|
| KAMA v1 | 53 | 0.70 | 0.60 | 6.5% |
| ts_trend_significance_v1 | **9** | 0.52 | 0.50 | **1.2%** |

**The sparse-trading claim is fully VALIDATED:** 6× fewer trades, 5× less cost drag,
near cost-immunity. But KAMA's gross edge on (liquid) AAPL wins net at low costs.
**Cost-sensitivity crossover ≈ 12–15 bp/side:** below it KAMA wins; above it
`ts_trend` wins decisively (at 40 bp KAMA is net-NEGATIVE, ts_trend Sharpe 0.35).
**Verdict: not a KAMA-killer on liquid names, but the superior tool for
spread-heavy / illiquid / small-account execution** — i.e. plausibly our live MT5
instruments (gold/FX). Also more defensive (skew +0.63, MaxDD −10.4% vs −15.2%).
Kept as a live strategy, scoped by execution cost. *(Caveat: comparison conflates
the sparse signal with YZ vol-targeting vs KAMA's fixed sizing.)*

## 7. Robust walk-forward REVERSAL (2026-06-25) — the §6 crossover does NOT hold
Tuned BOTH `ts_trend_significance_v1` and `kama_bbands_v1` with the **robust
block-bootstrap optimizer**, costs active, on AAPL 2021-26. Net stitched-OOS:

| | LOW ~5bp | HIGH ~25bp |
|---|---|---|
| KAMA v1 (robust) | **Sharpe 1.02**, 8/14 folds+ | **Sharpe 0.60**, 8/14 folds+ |
| ts_trend (robust) | 0.91, 3/14 folds+ | **−0.33**, 2/14 folds+ |

Even with 1-year OOS folds (fairest case) KAMA wins at high cost (0.85 vs 0.53).
**KAMA wins at BOTH cost levels OOS — the §6 "~15bp crossover" was an in-sample,
full-period, default-param artifact that does NOT survive walk-forward.**
**Root cause:** ts_trend is too **sparse** single-asset (just 6 OOS trades in 3y)
⇒ ~0.4 trades/quarter ⇒ statistically fragile OOS (folds+ 2-3/14). Low turnover
cuts cost-drag (real) but the low trade COUNT kills generalization. The Baltas–
Kosowski edge genuinely needs the **cross-asset breadth** (75 futures) to average
out per-instrument sparseness — same lesson as JPM/turning-point: `needs_data`,
not single-asset. **Salvage:** Yang–Zhang vol (`indicators/volatility.py`) remains
a `live_ready` reusable win. **A vindication of the robust WFA gate — it caught an
in-sample mirage before any capital.**

Related: [[Momentum Strategies Across Asset Classes (JPM Kolanovic)]],
[[Constructing TSMOM Portfolios with Deep Multi-Task Learning (Ong Herremans)]]
(the ML version of "vol-estimator matters").
