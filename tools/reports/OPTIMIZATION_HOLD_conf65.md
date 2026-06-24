# Optimization HOLD — conf-65 strategy (risk/MM Optuna)

**Date:** 2026-06-24
**Decision:** Risk/MM hyperparameter optimization (`tools/run_optimize.py`, Optuna) is
**ON HOLD** for the live conf-65 strategy. Do **not** run or re-attempt it until the
trade history supports it (see *Re-attempt conditions*).

## Why — the diagnostic that drove this
A per-fold viability check (one backtest per walk-forward fold; study config: conf 65,
risk-based sizing, trailing + SMC) over the optimization span 2021-06-22 → 2025-06-01
(3 folds) plus the 2025-06 → 2026-06 holdout:

| Window | conf-65 trades | Verdict |
|---|---|---|
| fold1  2021-06-22 → 2022-10-15 | **0**  | below the 10-trade significance floor |
| fold2  2022-10-15 → 2024-02-07 | **0**  | below floor |
| fold3  2024-02-07 → 2025-06-01 | 27 | clears floor (rejected: 4 consec losses ≥ 4) |
| holdout 2025-06-01 → 2026-06-01 | 33 | clears floor (rejected: 4 consec losses ≥ 4) |

Key facts:
- **2 of 3 folds have ZERO conf-65 trades** — the 2021→2024 window is a dead zone for
  conf-65 entries (independently confirmed by the P2.5 H1 walk-forward, which also found
  0 trades 2022→2024).
- Trade count is set by the **frozen entry gate (conf 65)**, NOT by the risk/MM params
  Optuna tunes. So **no parameter set can make folds 1 & 2 clear the floor** — every
  trial rejects on fold 1, and a full study would propose **nothing**, guaranteed.
- Total conf-65 trades over 5 years ≈ 60, **all concentrated in the last ~1.5 years (2024+)**.

## Rationale for the HOLD
Optimizing **5 risk/MM parameters on ~27–33 trades concentrated in a single ~1.5-year
regime-period is curve-fitting** — the exact overfitting ("+26% mirage") failure mode
this architecture exists to prevent. The behaviour here is the system working as designed:
the conf-65 entry gate is correctly being highly selective, and the optimizer's
significance floor is correctly refusing to "optimize" on too few trades. There is simply
**not enough conf-65 trade history, spread across time and regimes, to optimize honestly.**
The data says **"not yet."**

## What we did NOT do (and why)
- **Did not lower `MIN_TRADES_PER_FOLD`** — folds 1 & 2 have 0 trades; no floor change
  helps, and lowering it elsewhere merely sanctions optimizing on noise.
- **Did not shrink to 1 fold + holdout** — ~27 in-sample trades for 5 params is
  overfit-prone and discards the multi-fold consistency check.
- **Did not lower the backtest entry gate (e.g. conf 55)** — that optimizes a *different*
  trade population than the conf-65 live gate (and the structural-SL guardrails mandate
  conf ≥ 65), so the result would not transfer.

## Re-attempt conditions
Revisit optimization ONLY when the data supports it:
1. **Materially more conf-65 trade history**, spread across time/regimes — accruing as
   live/paper trading produces real closes, or via a deliberately higher-frequency config.
2. Re-run the **per-fold viability diagnostic first** (trade count + regime coverage per
   fold). Proceed to a full study only if each fold clears the significance floor with
   regime coverage.
3. Never relax the entry gate or the significance/KPI constraints merely to force a proposal.

## Tooling status
`tools/run_optimize.py` is **built, tested (11/11), reproducible (seeded), holdout-gated**
— it is READY. This HOLD is about **data sufficiency, not the tool.** When the data
qualifies, the optimizer engages with every anti-mirage guard intact (worst-regime
minimax, fold-consistency penalty, hard KPI/significance/regime/streak constraints,
pristine holdout gate), and any proposal still requires gated HITL + the live Post-Trade
Analyst as the forward check.
