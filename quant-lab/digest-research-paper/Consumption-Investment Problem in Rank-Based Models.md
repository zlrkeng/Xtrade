---
title: "Consumption-Investment Problem in Rank-Based Models"
authors: "David Itkin (LSE — Dept. of Statistics)"
arxiv: "2510.20763v1 [q-fin.MF]"
date: 2025-10-23
created: 2026-06-25
tags:
  - strategy_type/portfolio_optimization
  - strategy_type/statistical_arbitrage
  - strategy_type/stochastic_portfolio_theory
  - asset_class/equities
  - market_regime/regime_agnostic
  - market_regime/ranging
  - math_model/stochastic_control
  - math_model/hjb_pde
  - math_model/reflected_sde
  - math_model/markov
  - tradability/theoretical
status: digest_completed
source_file: "1.1.pdf"
links:
  - "[[Library_Index]]"
---

# Consumption-Investment Problem in Rank-Based Models

> **TL;DR.** Solves the classic Merton consumption-investment problem when equity
> returns follow a **rank-based model** (Stochastic Portfolio Theory): an asset's
> drift/volatility depend on the *rank* it occupies in the market, not its name.
> The core math contribution is an **HJB equation with Neumann boundary
> conditions** (because the ranked-capitalization process is a *reflected* SDE),
> plus a verification theorem. For "first-order" (constant-coefficient) models it
> derives **explicit, Merton-like optimal portfolios** — including the normally
> *intractable* "open-market" (top-N-ranks-only) case. **No data, no backtest:
> this is a normative theory paper, not a trading strategy.**

> **Extraction note.** The source PDF's equations did not extract cleanly (no
> image renderer available). Equations below are reconstructed to their canonical
> form from the layout text + standard stochastic-control results; section/eqn
> numbers reference the paper. Treat constants in (4.3) as structural, not exact.

---

## 1. Core Thesis & Alpha Source — *why would this work?*

**Premise (Stochastic Portfolio Theory, Fernholz).** In a large equity market,
the *named* drifts $\mu_i$ are notoriously impossible to estimate, but the
**capital distribution by rank** (the curve of market weights from #1 to #d) is
empirically remarkably *stable* over decades. Rank-based models exploit this:
parameters are attached to **ranks**, not companies.

**Where the edge comes from (implicit, not proven here):**
1. **Rank-based rebalancing = cross-sectional mean reversion.** Holding a fixed
   weight *per rank* forces you to trim names that rose in rank and add names that
   fell — a systematic contrarian trade. In SPT this can generate **relative
   arbitrage** vs the cap-weighted market (the "diversity premium").
2. **Estimable drift.** The decisive practical claim: rank drifts $\bar\mu_k$ can
   be calibrated from **collision local times** (how often adjacent ranks swap),
   sidestepping the unsolvable named-drift estimation that cripples classic
   Merton/Markowitz.
3. **Tractability under realistic universe constraints.** "Invest only in ranks
   $[n,N]$" (e.g. the top 500 ≈ an S&P-500 proxy) is *intractable* in standard
   Merton but **explicitly solvable** here.

> The "alpha" is therefore a **portfolio-construction / relative-value** effect,
> not a timing signal. The paper supplies the *optimal control*, assuming the SPT
> model is true; it does **not** demonstrate out-performance empirically.

---

## 2. Mathematical Formulations

### 2.1 Objective (value function, eqn 1.1)
$$
v(t,x,w)=\sup_{(\pi,c)\in\mathcal A_T(t,x,w)}
\mathbb E_{t,x}\!\left[\int_t^T e^{-\delta s}\,U_1\!\big(c(s)\big)\,ds
+U_2\!\big(V^{w,c}(T)\big)\right]
$$
$\delta>0$ patience/discount; $U_1,U_2$ concave increasing utilities; $\pi$ =
portfolio weights, $c$ = consumption rate, $w$ = initial wealth.

### 2.2 Rank-based market (eqn 2.1)
$$
\frac{dX_i(s)}{X_i(s)}=\mu_i(s,X(s))\,ds+\sum_{j=1}^d\sigma_{ij}(s,X(s))\,dW_j(s)
$$
with the **rank-switching coefficients**
$$
\mu_i(t,x)=\sum_{k=1}^d\bar\mu_k\big(t,x_{()}\big)\mathbf 1_{\{R_i(x)=k\}},\qquad
\sigma_{ij}(t,x)=\sum_{k,\ell}\bar\sigma_{k\ell}\big(t,x_{()}\big)
\mathbf 1_{\{R_i(x)=k,\,R_j(x)=\ell\}}
$$
where $R_i(x)$ = current rank of asset $i$, $x_{()}$ = decreasing order statistics.
**These coefficients are discontinuous** (they jump when two assets swap rank) —
the source of all technical difficulty.

### 2.3 The key trick — ranked process is a *reflected* SDE (eqn 2.3–2.4)
The **ranked** capitalizations $Y=X_{()}$ satisfy an RSDE with **normal
reflection** on the wedge $\overline{(0,\infty)^d_{\ge}}=\{y_1\ge\dots\ge y_d\}$:
$$
\frac{dY_k(s)}{Y_k(s)}=\bar\mu_k\,ds+\sum_\ell\bar\sigma_{k\ell}\,dB_\ell(s)+d\Lambda_k(s)
$$
$\Lambda_k$ = reflection (local-time) term accumulating at **rank collisions**
($Y_k=Y_{k+1}$). Unlike the named coefficients, the *ranked* coefficients are
regular ⇒ tractable.

### 2.4 Wealth dynamics
$$
dV^{w,c}(s)=V^{w,c}(s)\Big[\big(r+\pi(s)^\top(\mu-r\mathbf 1_d)-c(s)\big)ds
+\pi(s)^\top\sigma\,dW(s)\Big],\quad \pi_0=1-\mathbf 1_d^\top\pi
$$

### 2.5 HJB with Neumann boundary conditions (eqn 3.3, 3.5)
$$
0=(\partial_t+\mathcal L^Y)\bar v(t,y,w)+\sup_{(\pi,c)\in A(y,w)}
H^{\pi,c}\big(t,y,w,\nabla\bar v,\nabla^2\bar v\big)\quad\text{on }D_>,\qquad
\bar v(T,y,w)=U_2(w)
$$
$$
\boxed{\;\nabla_y\bar v(t,y,w)\cdot n(y)=0\quad\text{on the collision boundary }\partial D_=\;}
$$
with Hamiltonian (eqn 3.4)
$$
H^{\pi,c}=w\,\partial_w\bar v\,(r+\pi^\top(\mu-r\mathbf 1_d))
+w\,\pi^\top\!\sigma\,\nabla_w\nabla_y\bar v
+\tfrac{w^2}{2}\partial_{ww}\bar v\,\pi^\top a\,\pi-c\,\partial_w\bar v+e^{-\delta t}U_1(c),
\quad a=\sigma\sigma^\top.
$$
The Neumann condition (normal $n(y)=e_k-e_{k+1}$ at a two-way tie) is what makes
the reflection terms vanish in the verification proof (**Theorem 3.2**), which
proves $v(t,x,w)=\bar v(t,x_{()},w)$ and gives the optimal feedback control.

### 2.6 First-order model — explicit solutions (Section 4, power utility $U(w)=\frac{w^{1-\gamma}}{1-\gamma}$)
Constant ranked coefficients $\bar\mu_k\equiv\mu$, $\bar\sigma\equiv\sigma$.

**(4.1) Unconstrained — the Merton solution, applied by RANK:**
$$
\pi^\*=\frac1\gamma\,a^{-1}(\mu-r\mathbf 1_d)\quad\text{(Merton fraction)},\qquad
\pi^\*_i(x)=\sum_k \pi^\*_k\,\mathbf 1_{\{R_i(x)=k\}}
$$
$$
c^\*(t,w)=f(t;\lambda)\,w,\qquad v(t,w)=f(t;\lambda)\,\frac{w^{1-\gamma}}{1-\gamma},\qquad
\lambda=(1-\gamma)\!\left[r+\tfrac{1}{2\gamma}(\mu-r\mathbf 1_d)^\top a^{-1}(\mu-r\mathbf 1_d)\right]
$$
($f(t;\lambda)$ solves the standard Merton consumption ODE with terminal $f(T)=1$.)

**(4.2) Open-market constraint (ranks $[n,N]$ only):** truncated Merton fraction
$$
\pi^\*=\frac1\gamma\,(a_{[n:N]})^{-1}\big(\mu_{[n:N]}-r\mathbf 1_{N-n+1}\big)
$$
— **explicit**, even though the analogous *named* problem is intractable. The
optimum depends only on the parameters of the in-window ranks.

**(4.3) Fully-invested + open-market ($\mathbf 1^\top\pi=1$):** a QP with one
linear constraint; explicit Lagrange-corrected fraction
$$
\pi^\*\propto(a_{[n:N]})^{-1}\!\left[\mu_{[n:N]}+\theta\,\mathbf 1\right],\quad
\theta=\frac{1-\mathbf 1^\top(a_{[n:N]})^{-1}\mu_{[n:N]}}{\mathbf 1^\top(a_{[n:N]})^{-1}\mathbf 1}\ \text{(structural form)}.
$$

---

## 3. Concrete "Signal Logic" — operational translation
> ⚠️ **This paper has NO discrete entry/exit.** It is a *continuous-rebalancing
> allocation rule*. The closest operational reading:

- **Allocation (the "entry"):** hold weight $\pi^\*_k$ in whichever name currently
  occupies **rank $k$**; rebalance periodically (daily/weekly) toward those
  rank-weights. $\pi^\*=\frac1\gamma a^{-1}(\mu-r\mathbf 1)$ — an inverse-covariance,
  risk-aversion-scaled tilt on the **ranked** drift.
- **Rebalance trigger (the live signal):** when a name **changes rank**, its target
  weight changes ⇒ trade. Mechanically this *trims rank-climbers, adds
  rank-fallers* (cross-sectional mean reversion).
- **Universe entry/exit (open-market version):** a name **enters** the book when it
  rises into ranks $[n,N]$ (e.g. into the top 500) and is **liquidated** when it
  drops out — a rules-based, capacity-aware universe.
- **Risk / sizing:** controlled by risk-aversion $\gamma$ (↑$\gamma$ ⇒ smaller,
  more conservative tilts) and the consumption rate $c^\*=f(t;\lambda)w$. Leverage
  /shorting allowed in the unconstrained case; the **fully-invested** constraint
  ($\mathbf 1^\top\pi=1$) caps gross exposure.

---

## 4. Institutional Risks / Assumptions — *what could break this?*

| # | Assumption in the paper | Why it breaks in production |
|---|---|---|
| 1 | **Frictionless** (no costs/slippage) | The rank-rebalancing edge lives *at rank boundaries* — exactly where collisions (and thus turnover) are highest. Net-of-cost the edge can flip negative. **#1 red flag.** |
| 2 | **Stable capital distribution** (SPT premise) | Visibly violated 2019–2024 by mega-cap concentration ("Mag 7"). A constant-coefficient first-order model would have badly under-weighted the top ranks. |
| 3 | **Constant ranked $\mu,\sigma$** (first-order) | Real ranked drifts/vols are time-varying and state-dependent; the clean explicit solution is a strong idealization. |
| 4 | **$a^{-1}$ of a large covariance** | Inverse-covariance of hundreds of names is the same fragile, error-amplifying object that makes raw Markowitz unusable. |
| 5 | **Continuous trading / local-time machinery** | An idealization; discrete rebalancing + reflection at collisions is hard to implement faithfully. |
| 6 | **CRRA single investor, no benchmark/liabilities** | Optimizes *utility of wealth*, not tracking error or alpha vs a mandate. |
| 7 | **Optimal ≠ profitable** | It's a normative "best allocation IF the model holds" — no empirical claim that rank-based beats the market. |

---

## 5. Relevance to Xtrade (fit assessment)
- **Paradigm gap:** Our current lab is **single-asset, momentum/trend** (KAMA on
  one symbol via MT5). This is a **cross-sectional, many-asset equity portfolio**
  problem. Direct reuse in the current pipeline ≈ **none**.
- **Reusable nugget:** the *rank-based estimability* idea and *cross-sectional
  rank rebalancing* are a legitimate, cheap-to-test research thread (equal-weight
  vs cap-weight vs diversity-weighting) — but that test does **not** require any of
  this continuous-control machinery.

Related (forward links, to digest later): [[Fast and Slow Momentum Strategies]],
[[Continuous Time Analysis of Momentum Methods]],
[[Bootstrap Robust Optimization for Portfolios and Trading Strategies]].
