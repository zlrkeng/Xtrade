# XTrade — Developer Proposals, Roadmap & Next Steps

**Branch:** `feat/lean-regime-spine` · **Instrument:** GOLDm# (H4) · **Author:** engine review, Phase 5

This document accompanies the structural changes on this branch. It (1) records
what was implemented and why, (2) reports a key finding that **refuted part of an
earlier hypothesis**, and (3) answers the four open questions: timeframe
migration, out-of-sample validation, alternative risk features, and long-term
vision.

---

## 0. TL;DR

* The per-filter ablation (5y, GOLDm#, $500) showed **only `regime_filter`
  improves the raw edge** (DD 75%→50%, PF 1.43→2.06, expectancy ~×2). Three
  filters are inert in isolation (`htf_filter`, `partial_tp`, `asym_sizing`);
  three erode the edge (`kill_zone`, `volume_veto`, `trailing_stop`).
* New **`lean` mode** = regime spine only. It out-trades and out-earns the
  7-filter stack, but **still breaches the 35% MaxDD KPI on small accounts** —
  because the constraint is structural (broker min-lot), not signal quality.
* The **drawdown circuit**, now modeled in the backtest, **does not fix the
  small-account drawdown**. On a min-lot account it freezes trading after a
  realized losing streak: max-DD is unchanged and recovery is forgone. It is a
  capital-preservation backstop, not a returns or DD optimizer. *This corrects
  the earlier "regime + circuit beats stacking" hypothesis.*
* Small accounts are **viable** under the broker-verified spec (contract 1.0,
  min lot 0.1): worst-case min-lot DD is ~$10.73, so every tier $100+ holds the
  35% KPI and the capital floor is ~$43 (it was a phantom $371 under the old
  100/0.01 convention). The `--skip-subfloor` guard's role is now narrow: at 1%
  risk with ATR stops a trade only sizes *above* the 0.1 min lot from ~$270 up;
  below that the account is forced to the 0.1 floor (slightly over its 1% budget,
  but nowhere near ruin), and the guard can skip those trades if you'd rather
  stay flat than over-risk.
* **Standout result: `lean` (regime) on H1 is the first config anywhere to hold
  the 35% MaxDD KPI with volume *and* return** — 27.6% DD, +83%, 80 trades over
  2y, vs nothing on H4 clearing 35% without starving to 13 trades. This makes
  the **H1 migration the highest-value next step** (pending the cost model, §4.1).

---

## 1. Structural changes implemented (this branch)

All engine changes are **opt-in and default-off** — no change to live execution
or existing backtests unless a flag is set.

### `xtrade/quant/backtest.py`
| Param | Default | Effect |
|---|---|---|
| `use_dd_circuit` | `False` | In-loop model of `xtrade.risk.dd_circuit`: marks open risk to the bar close each bar, tracks peak equity, **halts** new entries at `dd_halt_pct` (default `Settings.max_dd_pct`=30%), **force-flattens** at `dd_flatten_pct` (default 33%) and resets the high-water mark (the "manual reset & resume" live model). In-memory only — never touches `drawdown_state.json`. |
| `skip_below_min_lot` | `False` | Capital-adequacy guard. If the risk-based lot the account *wants* is below the 0.1 broker minimum, the trade is **skipped** instead of clamped up to an oversized 0.1 position. |
| `dd_halt_pct`, `dd_flatten_pct` | `None`→Settings | Override circuit thresholds. |

New telemetry in `filters_telemetry`: `dd_halt_blocks`, `dd_flatten_events`,
`subfloor_skips`, plus the two flag echoes.

### `tools/run_tier_backtest.py` (multi-mode)
* `--mode lean` (regime spine only) and `--mode all` (baseline + lean + upgraded).
* `--dd-circuit` / `--skip-subfloor` overlays (layer onto any mode).
* `--timeframe`, `--hold`, `--kz-start`, `--kz-end` to drive the timeframe and
  kill-zone experiments below.
* Risk-feature telemetry footer under each table.

**Verification:** the 17 quant/risk unit tests pass unchanged; baseline backtests
are byte-for-byte identical with the new flags off (additivity confirmed).

---

## 2. Q1 — Timeframe migration (H1 vs M15)

**Recommendation: migrate signal generation to H1. Defer M15 until transaction
costs are modeled.**

Reasoning:

1. **The kill-zone is an intraday concept mis-applied to H4.** On H4 the 12–16
   UTC window matches exactly **one of six daily bars** (only the 12:00 bar) —
   an 83% structural rejection that has nothing to do with the session edge. On
   **H1** the same window is **4 of 24 bars** (12,13,14,15) — it now actually
   *selects the London/NY overlap* as intended. On **M15** it is 16 of 96 bars.
   So the concept only becomes meaningful intraday.

2. **H1 also fixes the thin-sample problem.** The 7-filter H4 stack produced
   just 13 trades in 5 years — too few to trust. H1 quadruples the bar count and
   should materially raise trade volume, tightening the confidence intervals on
   win-rate / R:R that currently make every conclusion provisional.

3. **M15 is a trap until costs are modeled.** `SimulatedBroker` currently models
   **no spread and no commission** (`slippage_pct` defaults to 0). On H4/H1 the
   ATR-based stop (≈$15–40 on gold) dwarfs the ~$0.20–0.40 spread, so the
   omission is tolerable. On M15 the stop shrinks toward the spread, and a
   cost-free backtest becomes **fiction** — it will show a phantom edge that
   evaporates live. M15 must wait for the transaction-cost model (see §4).

4. **Migration is not free even to H1.** `max_holdtime_bars`, the structure
   lookbacks (n=20/100), and ATR-scaled SL/TP are calibrated for H4. On H1 the
   stop is ~4× tighter in time; `--hold` must scale (≈320 bars ≈ the old 80×H4
   horizon) and the regime/ADR thresholds should be re-tuned, then re-validated
   per §3.

**Empirical result (GOLDm# H1, $500, 2y, hold=320):**

| Config | Trades | Win% | R:R | PF | Exp$ | DD% | Return% |
|---|--:|--:|--:|--:|--:|--:|--:|
| baseline | 137 | 38.0 | 1.85 | 1.13 | 2.31 | 105.9% | +63% |
| kill_zone only | 70 | 35.7 | 1.89 | 1.05 | 0.88 | 49.6% | +12% |
| **regime only** | **80** | **41.2** | **2.00** | **1.41** | **5.20** | **27.6%** | **+83%** |
| ALL-7 | 49 | 61.2 | 1.28 | 2.01 | 7.92 | 27.6% | +0.6% |

Reproduce: `python -m tools.run_tier_backtest --timeframe H1 --hold 320 --ablation --ablation-balance 500 --years 2`

Two conclusions:

1. **`regime` on H1 is the first config (across every H4 and H1 run) to hold the
   35% MaxDD KPI *with* volume and return: 27.6% DD, +83%, 80 trades.** On H4 no
   config cleared 35% without starving to 13 trades. Mechanism: tighter H1 stops
   → smaller per-trade dollar loss at the 0.1-lot floor → lower drawdown. This
   is the strongest single argument for the migration — **paired with the lean
   spine, not the full stack** (ALL-7 on H1 strangles return back to +0.6%).

2. **The kill-zone does NOT become an edge filter on H1.** It still erodes
   expectancy ($2.31→$0.88) and PF (1.13→1.05); its only effect is
   drawdown-by-trading-less. So H1's value is the tighter-stop drawdown
   reduction on the regime spine, *not* a rehabilitated kill-zone — drop it.

**Cost check — RESOLVED, the edge survives (§4.1 cost model now implemented).**
Re-running H1 lean at the broker's real $0.32/oz spread:

| Scenario | Trades | PF | Exp$ | DD% | Net Return | Txn cost |
|---|--:|--:|--:|--:|--:|--:|
| gross | 80 | 1.41 | 5.20 | 27.6% | +83.3% | $0 |
| **real spread $0.32** | 80 | 1.38 | 4.88 | 27.8% | **+78.1%** | $25.60 |
| + $7/lot commission | 80 | 1.37 | 4.81 | 27.9% | +77.0% | $31.20 |
| stress 2× spread | 80 | 1.35 | 4.56 | 28.1% | +73.0% | $51.20 |

The +83% nets to **+78.1%** (≈6% drag) and stays KPI-compliant (27.8% DD). It is
*selective* (80 trades/2y), so the $0.32/trade spread is only ~6% of the $5.20
expectancy. Robust even at 2× spread. Reproduce:
`python -m tools.run_tier_backtest --timeframe H1 --hold 320 --mode lean --tiers 500 --years 2 --spread 0.32`

Still a single 2y in-sample window — validate per §3 (OOS split, Monte Carlo,
XAGUSD) before any live change.

> Action: adopt H1 + lean (regime) behind a config switch; drop the kill-zone;
> keep H4 available; gate M15 on the cost model; OOS-validate per §3.

---

## 3. Q2 — Out-of-sample validation roadmap

The strategy has **no fitted parameters** today (filters/thresholds are
hand-set), so classic "walk-forward optimization" only becomes necessary once we
start *tuning* (regime thresholds, SL/TP, H1 re-calibration). The validation
ladder, in priority order:

1. **Anchored out-of-sample time split (do first, cheap).** Freeze the lean
   structure on 2021-2024; validate untouched on 2024-2026. Edge must survive
   on the held-out tail. No code beyond a `--from/--to` split.

2. **Trade-sequence Monte Carlo (best tool for *risk of ruin*).** The single
   observed $10.73/$37.7 max-DD (upgraded/baseline) is **one path**. Bootstrap/reshuffle the realized
   trade sequence (10k resamples) to get the **distribution** of max-drawdown and
   terminal equity, and a true ruin probability per tier. Proposed: a
   `--montecarlo` mode that resamples `BacktestResult.trades`.

3. **Regime stratification.** Use `detect_volatility_regime` to split results
   into trending/ranging/high-vol buckets and confirm the regime-filter edge
   isn't concentrated in a single regime that may not recur.

4. **Cross-instrument control.** Re-run on a correlated-but-distinct series —
   **XAGUSD (silver)** is the natural choice, or a second broker's gold feed — to
   check the edge isn't an artifact of this symbol/period/broker. The tool is
   already symbol-parameterized (`--symbol`).

5. **Walk-forward with purged K-fold + embargo (when we tune).** Once parameters
   are optimized, use López de Prado's purged, embargoed CV to prevent temporal
   leakage; report in-sample vs out-of-sample degradation as the headline metric.

> Minimum bar before any live change: pass (1), (2) and (4). (5) is required
> only once we introduce fitted parameters.

---

## 4. Q3 — Alternative architecture & risk features (this phase)

0. **GOLDm# contract spec — RESOLVED & FIXED (2026-06-16).** Confirmed live via
   MT5: GOLDm# is `trade_contract_size = 1.0` and `volume_min = 0.1` (XM Global).
   The engine's old `contract_size = 100` / `broker_min_lot = 0.01` modeled a
   1-oz minimum — 10× the real 0.1-oz floor — and so overstated small-account
   drawdown **exactly 10×**. Now corrected across `config`, `sizing`, `backtest`,
   `paper_trading`, `exposure` and `pipeline`: worst-case min-lot DD
   $107→**$10.73**, `min_viable_balance` $371→**$42.86**, and every tier
   $100–$1000 holds the 35% KPI. (The live order path already clamped to the real
   `volume_min`, so live risk was never actually 10× off — only the simulated
   backtest was.) **$100–$300 accounts are viable.** Full suite green (28/28).

1. **Transaction-cost model in `SimulatedBroker`** — *implemented this branch.*
   Configurable spread (price units) + round-turn commission, charged per closed
   trade, surfaced as `stats["total_cost"]`; defaults 0 so existing behavior and
   tests are unchanged. Result: H1 lean survives the real $0.32 spread (+83% →
   +78%, see §2). Still missing: **session-dependent spread** (gold widens at
   rollover / off-hours) and per-side slippage on stop fills — refinements before
   trusting M15.

2. **Volatility-targeted sizing** (alternative to fixed-fractional). Size to a
   target **dollar volatility** per trade (e.g. position s.t. 1σ daily move = X%
   of equity) rather than a fixed risk%. This naturally shrinks size in hot
   regimes and is a cleaner lever than the (inert-at-floor) `asym_sizing`.

3. **DD-circuit cooldown model.** The current backtest circuit freezes after a
   30% realized drawdown (faithful to live's halt-and-await-human). Add an
   optional **cooldown-and-reset** (resume after N bars / once equity stabilizes)
   so we can study a semi-automatic breaker — and quantify how much recovery the
   freeze actually costs.

4. **Capital-adequacy gate in live execution.** Promote `skip_below_min_lot`
   from backtest-only to a precondition in `execute_trade`: refuse (or warn on)
   any order whose risk-based lot would clamp up to the min-lot floor. This is
   the live counterpart of the guard and directly enforces "don't trade
   undercapitalized."

5. **Fix or retire `htf_filter`.** The ablation showed it rejects 0/58 trades in
   the backtest while its unit tests pass — i.e. a wiring/data-shape issue in the
   backtest call path, not the function. (Investigation already filed.)

---

## 5. Q4 — Long-term vision (ML & adaptive logic)

The ablation contains the thesis for the whole roadmap: **a single conditioning
variable (`regime`) doubled expectancy.** That is direct evidence that *the alpha
lives in conditioning the signal on context*, not in adding more hand-built
veto filters. The long-term arc is to learn that conditioning rather than guess
it.

1. **Meta-labeling (López de Prado).** Keep the deterministic, auditable
   `score_signal` as the **primary** (when/where to consider a trade). Train a
   secondary ML model (gradient-boosted trees / calibrated logistic) on the
   feature set we already compute — regime, ADR percentile, structure state,
   `prob_hl`, VWAP distance, session — to output **P(win)** and decide *take /
   skip / size*. This is exactly what the 7 filters attempt crudely; meta-
   labeling does it learned and jointly-optimized, and it generalizes the
   regime-filter win.

2. **Probability calibration + fractional-Kelly sizing.** Calibrate P(win)
   (isotonic/Platt) and size with a capped fractional Kelly, hard-bounded by the
   dd-circuit and the capital-adequacy gate. Trade only when
   `P(win)·RR − (1−P(win)) > threshold`.

3. **Regime-switching / adaptive parameters.** An HMM or change-point detector
   over volatility/trend state selects among pre-validated parameter sets
   (trending vs ranging), instead of one static config. The existing
   `detect_volatility_regime` is the seed.

4. **Reproducible, leakage-safe research harness.** Build on the existing
   snapshot/parity infrastructure: a feature store, seeded runs, purged-CV
   splits, and experiment tracking — so every model claim is reproducible and
   every backtest is point-in-time correct.

5. **Live drift monitoring.** Track live vs backtest expectancy and feature
   distributions; alert on concept drift (edge decay) and auto-throttle to paper
   when live performance departs from the validated envelope.

**Guardrail (non-negotiable):** ML stays a **meta-labeling / sizing layer on top
of** the deterministic signal — never an unsupervised black box placing orders.
The `kill_switch`, `dd_circuit`, exposure cap and capital-adequacy gate remain
hard, auditable guarantees independent of any model.

---

## 6. Suggested sequencing

| Phase | Work | Gate |
|---|---|---|
| **5a (now)** | Lean mode, dd-circuit, sub-floor guard, transaction-cost model (this branch, done); **verify GOLDm# contract spec (§4.0)**; fix `htf_filter` | Unit tests green; additivity preserved; contract spec confirmed |
| **5b** | H1 migration behind a config switch; re-tune regime/ADR/hold for H1 | OOS split §3.1 + Monte Carlo §3.2 |
| **5c** | Cross-instrument (XAGUSD) + regime stratification | Edge survives §3.3–3.4 |
| **6** | Meta-labeling model + calibrated Kelly sizing | Purged-CV §3.5; live drift monitor |

> Bottom line: the engine has a **real but thin** edge (regime-conditioned) and a
> **structural** small-account constraint (min-lot floor) that no filter or
> circuit removes — only capital or a different instrument/cost structure does.
> The near-term wins are H1 + costs + meta-labeling, each validated OOS before it
> touches live capital.
