---
title: "Momentum Strategies Across Asset Classes — Risk Factor Approach to Trend Following"
authors: "Marko Kolanovic, Zhen Wei (J.P. Morgan Quantitative & Derivatives Strategy)"
venue: "J.P. Morgan Systematic Cross-Asset Strategy (sell-side research), ~183pp"
date: 2015-04-15
created: 2026-06-25
tags:
  - strategy_type/momentum
  - strategy_type/trend_following
  - strategy_type/time_series_momentum
  - strategy_type/cross_sectional_momentum
  - strategy_type/risk_premia
  - asset_class/multi_asset
  - asset_class/equities
  - asset_class/fixed_income
  - asset_class/fx
  - market_regime/trending
  - market_regime/crisis_alpha
  - market_regime/anti_mean_reverting
  - math_model/time_series
  - math_model/cross_sectional_ranking
  - math_model/risk_parity
  - math_model/basic_algebra
  - tradability/live_ready
status: digest_completed
source_file: "1.2 รายงานเชิงปฏิบัติและการออกแบบสถาปัตยกรรมระบบ (Implementation Framework).pdf"
links:
  - "[[Library_Index]]"
  - "[[strategy_kama_bbands_v1]]"
---

# Momentum Strategies Across Asset Classes — Risk Factor Approach to Trend Following

> 🟢 **PASSED TRIAGE → FULL DIGEST.** Despite the (misleading Thai) filename, this
> is the J.P. Morgan institutional framework for **momentum / trend-following**
> across equities, bonds, FX (and commodities) — directly aligned with our
> trend lab. **Most actionable paper to date.** `tradability/live_ready`.

> **TL;DR.** A practitioner's design-and-risk framework for momentum factors:
> the **Absolute (time-series)** vs **Relative (cross-sectional)** distinction,
> lookback / rebalance / cost trade-offs, inverse-vol sizing, and an explicit
> **risk-management overlay** (stop-loss, vol-control, Value/Reversion hedge for
> turning points). Documents the canonical momentum risk profile: **high Sharpe
> but negative skew + fat tails**; crisis-alpha (low/neg correlation in
> corrections); fails at **turning points** and in **mean-reverting** markets.

---

## 1. Core Thesis & Alpha Source
Momentum is a **persistent cross-asset risk premium** (40+ years of evidence).
The edge stems from behavioral **under-reaction / herding** and risk-transfer
(CTAs harvest trends). It is attractive precisely because it is **convex /
crisis-alpha**: low-to-negative correlation with traditional assets during
corrections — but you pay for that with **negative skewness** (momentum
"crashes" at sharp reversals).

## 2. Mathematical Formulations

**Prototype momentum factor (the report's baseline):** monthly-rebalanced
long/short — long the 3 assets with the highest, short the 3 with the lowest,
trailing **12-month** return; built per asset class (equities/bonds/FX).

**Absolute (time-series) momentum** — sign of an asset's own trailing return:
$$s_{i,t}=\operatorname{sign}\!\big(r_{i,\,t-L\to t}\big),\qquad
r_{i,\,t-L\to t}=\frac{P_{i,t}}{P_{i,t-L}}-1$$
Long if $s_{i,t}=+1$, short if $-1$ (equivalently: risky asset vs risk-free).
⇒ **time-varying net market exposure**; an absolute strategy is a *special case*
of relative momentum comparing one risky asset to the risk-free asset.

**Relative (cross-sectional) momentum** — rank the universe by $r_{i,t-L\to t}$;
long the top tercile, short the bottom tercile, rebalance monthly. Can be
constructed **market-neutral**.

**Inverse-volatility (risk-parity) sizing** — each factor/asset weighted
inversely to trailing **24-month** volatility:
$$w_i \propto \frac{1}{\sigma_i^{(24m)}}\quad\text{(target constant risk per leg)}$$

**Trend-signal alternatives** (the report tests several): trailing price return
over lookback $L\in\{1,3,6,12\}$ months; moving-average crossover
$\operatorname{sign}(\text{MA}_{\text{short}}-\text{MA}_{\text{long}})$; etc.

**Reported analytics:** Excess Return, StDev, MaxDD, MaxDD-duration, t-stat,
**Sharpe**, Hit Rate, **Skewness**, **Kurtosis**.

> Empirical finding: **Absolute momentum tends to out-perform Relative** (better
> captures the effect), though the two are highly correlated.

## 3. Concrete Signal Logic (Entry / Exit / Risk)
- **Entry:** long when trailing-$L$ return $>0$ (absolute) / asset in top tercile
  (relative); short when $<0$ / bottom tercile.
- **Exit / rebalance:** periodic (monthly baseline); **flip** on signal reversal.
  Shorter lookback ⇒ faster but higher turnover/cost.
- **Risk overlay (Chapter 3):**
  1. **Inverse-vol / vol-target sizing** (constant risk per leg).
  2. **Stop-loss** to cut the turning-point tail.
  3. **Value / Reversion overlay** added near suspected turning points (momentum
     and value are complementary — momentum fails where value works).
  4. **Cross-asset & cross-signal diversification** to kill idiosyncratic risk.

## 4. Institutional Risks / Assumptions
| Risk | Detail |
|---|---|
| **Negative skew / fat tails** | Momentum "works until it doesn't" — crashes on sharp reversals. *(Independently mirrors our own KAMA tearsheet: kurtosis 9.4.)* |
| **Regime dependence** | Underperforms in **mean-reverting / stationary** markets (low-yield, rich-valuation regimes) and at **turning points**. |
| **Transaction costs** | Erode short-lookback / high-rebalance variants; cost assumptions materially change rankings. |
| **Crowding / capacity** | Momentum & CTAs are crowded; reversals can be amplified by de-risking cascades. |
| **Design-choice overfitting** | "Virtually unlimited implementations" (lookback × filter × rebalance × universe) ⇒ severe multiple-testing / curve-fit risk. Our **walk-forward OOS gate** is the right antidote. |

## 5. Relevance to Xtrade — HIGH (actionable)
Our [[strategy_kama_bbands_v1]] **is** an absolute-momentum / trend signal, so this
report is the institutional scaffolding around it. Concrete, near-term experiments
(all fit our existing modular engine, no architecture change):
1. **New registry strategy:** a pure **time-series-momentum** signal
   $s_t=\operatorname{sign}(r_{t-L\to t})$ — benchmark vs KAMA on the same data.
2. **Inverse-vol sizing:** add a vol-target option to `BacktestConfig` (we use a
   fixed 50% now) — the report's risk-parity sizing.
3. **Turning-point hedge:** prototype a Value/Reversion veto (we already have a
   mean-reversion-flavored `%b` gate — extend it as a regime filter).
4. **Tail-risk monitoring:** the negative-skew/kurtosis warning validates keeping
   skew & kurtosis front-and-centre in the tearsheet (we already do).
> ⚠️ The full **cross-asset** version needs a multi-asset panel (`needs_data`);
> the **single-asset absolute-momentum** core is `live_ready` in our MT5 pipeline today.

## 6. Lab backtest result (RAG → Code, 2026-06-25)
Implemented as `jpm_ts_momentum_v1` (long-flat absolute momentum + vol-targeting)
and tested on AAPL 2023-2026 vs the [[strategy_kama_bbands_v1]] baseline (zero cost):

| | end value | return | Sharpe | MaxDD |
|---|---|---|---|---|
| **KAMA baseline** | **7380** | **+47.6%** | **1.31** | **-7.9%** |
| JPM TS-mom (lookback sweep 21→252) | 5115–6850 | +2.3%→+37.0% | **0.12–0.94** | -9.9%→-14.4% |

**Every** single-asset lookback is dominated by KAMA on return, Sharpe AND
drawdown (best JPM = L63, Sharpe 0.94). **Conclusion:** single-asset TS-momentum
is structurally weaker here — the JPM edge is a **diversified cross-asset**
effect; stripped to one stock it degrades into a laggy, whipsaw-prone trend
filter that also under-participates (vol-targeting cuts size in AAPL's high-vol
up-legs). Validates that the real alpha lives in the cross-asset breadth
(`needs_data`), not the single-asset core. **A successful falsification — caught
cheaply, in-sample, before any capital.**

## 7. Turning-point hedge experiment (FALSIFIED, 2026-06-25)
Built `kama_bbands_v2` = KAMA + the JPM turning-point hedge as an **Efficiency-Ratio
regime switch** (momentum in clean trends; mean-reversion oversold-%b bounce in
chop) + overbought-exhaustion exit. Tested vs v1 on **two** regimes:

| | 2023-26 (bull) Sharpe | 2021-26 (incl. -33% bear) Sharpe | MaxDD vs v1 |
|---|---|---|---|
| KAMA v1 | **1.31** | **0.70** | baseline |
| v2 hedged | 0.80 | 0.18 | **no improvement** (−15.8 vs −15.2) |

**Verdict: dominated in both regimes.** The single-asset **reversion sleeve catches
falling knives** (buying oversold %b in down-regimes), and the ER gate + overbought
exit cut momentum returns **without** protecting the downside (drawdown unchanged).
Only "win" was a positive-skew profile — not worth the Sharpe collapse. **Shelved.**
Lesson: JPM's turning-point hedge is a *cross-asset, long/short* construct; the
single-asset, long-only regime-switch analog does not survive contact with data.

## 8. The redemption — TRUE cross-sectional momentum SUCCEEDS (2026-06-25)
After the single-asset versions failed (§6, §7), built `xs_momentum_v1` on the new
multi-asset infrastructure: **rank a 4-asset macro basket [XAUUSD, EURUSD, GBPUSD,
USDJPY] by trailing return, long top-2 / short bottom-2, inverse-Yang–Zhang-vol
weighted, ~monthly rebalance.** Run through the **robust block-bootstrap
walk-forward gate** (2021-26):

| stitched-OOS | Sharpe | Calmar | Return | MaxDD | folds+ |
|---|---|---|---|---|---|
| zero cost | 0.760 | 0.830 | +19.4% | −6.3% | 5/7 |
| **~20 bp FX/gold** | **0.772** | 0.834 | +18.0% | −5.8% | 5/7 |

**🟢 The FIRST strategy to survive the robust walk-forward gate.** Positive,
consistent OOS (5/7 folds) AND **essentially cost-immune** (net Sharpe ≈ gross —
the monthly rebalance + robust low-turnover params don't bleed in spread). This is
the decisive confirmation of the session's recurring lesson: **the momentum edge is
a diversified, cross-asset / long-short effect** — it could never express
single-asset (every single-asset variant failed OOS), but the *true* cross-sectional
version is real and robust. `tradability/live_ready` (the live MT5 basket via
`MT5CsvAdapter`). Caveats: small 4-asset basket (concentrated 2/2); one window/proxy
(GC=F vs spot XAUUSD); confirm on a wider universe.

## 9. Universe expansion — "more breadth ≠ more alpha" (FALSIFIED, 2026-06-25)
Widened the basket 4 → 10 assets [+ XAGUSD, AUDUSD, USDCAD, USDCHF, SPX, NDX] and
re-ran the robust WFA. It got **decisively worse**:

| stitched-OOS | 4-asset | 10-asset |
|---|---|---|
| Sharpe (zero cost) | **0.760** | −0.054 |
| Sharpe (~20 bp) | **0.772** | **−0.764** |
| Return (~20 bp) | +18.0% | −24.8% |
| MaxDD (~20 bp) | −5.8% | −34.3% |

It also **lost cost-immunity**. Honest diagnosis (the data complicates the obvious
story): it is NOT simply "more correlated" — average |ρ| is actually *lower* for the
10-asset set (0.264 vs 0.315). The real damage: **(1) redundant near-duplicate pairs**
— NDX≈SPX (ρ=0.95), gold≈silver (0.77) — which cross-sectional ranking turns into
offsetting, churn-heavy trades; **(2) turnover scales with asset count** ⇒
cost-fragility (the 4-asset config was cost-immune precisely because it was
low-turnover); **(3) dilution** of the 4-asset basket's period-specific clean signal
(gold↑ / JPY↓). **Lesson: cross-sectional momentum needs CURATED, low-redundancy
universe construction (de-duplicate correlated clusters, cap turnover) — not raw
asset count.** The 4-asset basket remains the validated edge; *effective* breadth ≠
*more* instruments.

Related: [[Slow Momentum with Fast Reversion (Wood Zohren)]],
[[Constructing TSMOM Portfolios with Deep Multi-Task Learning (Ong Herremans)]],
[[Improving TSMOM - Volatility Estimators and Trading Signals (Baltas Kosowski)]] (Yang–Zhang vol).
