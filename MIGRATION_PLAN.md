# Xtrade — Migration Plan v2 (function-level)

Status: draft, awaiting user sign-off. Last updated 2026-05-17.

This document is the execution-level companion to `ORG_FRAMEWORK.md`. Where the framework document describes the *what* and *why* of the team-aligned structure, this plan specifies the *where* and *in what order* for every function in `gold_ai_pro_v4_1 (26).py` (4797 lines, ~100 functions).

The team packages are nested under `xtrade/` (`xtrade/quant`, `xtrade/engineering`, `xtrade/risk`, `xtrade/portfolio`, `xtrade/workflow`, `xtrade/ui`), matching the skeleton stood up in the previous session and the layout described in `ORG_FRAMEWORK.md`. This plan adds two pieces the skeleton was missing: `xtrade/ui/` and `xtrade/config.py`.

---

## 1. Hidden side effects that must be defused first

These are the things that make v26 currently impossible to import as a library:

| Issue | Location | Why it blocks the refactor | Fix |
| --- | --- | --- | --- |
| `mt5.initialize()` at module load | lines 70–71 | Imports trigger a broker connection; tests cannot import any code without MT5 installed and configured. | Move into `engineering/mt5_client.ensure_mt5()`. Call lazily from each fetcher and from the dashboard entry point. |
| `st.error("MT5 Connection Failed"); st.stop()` at module load | line 71 | Couples module load to Streamlit's request lifecycle. | Same fix. The library raises; only the dashboard catches and calls `st.error`. |
| Global mutable config (`SYMBOL`, `RISK_PERCENT`, `ACCOUNT_BALANCE`, ...) reassigned by the sidebar | lines 3607–3617 mutate the lines 38–60 globals | Functions read these globals at call time. Refactor must pass them in explicitly or read from a shared config object. | Introduce `config.py` with a `Settings` dataclass. Sidebar produces a `Settings` instance; functions take `settings` (or specific values) as arguments. Backwards-compatible during transition: keep module-level constants in place and add `settings` overloads. |
| Color palette `C` is used by both indicator output and UI markdown | line 61 used in `analyze_volume_v2` (line ~3500s) and dashboard CSS | Mixes UI concerns into pure functions. | Move `C` to `ui/palette.py`. Volume-analysis functions return structured data; UI formats. (Defer this cleanup — not blocking.) |

---

## 2. Function → target module map

Every public function in `gold_ai_pro_v4_1 (26).py` mapped to its destination. Line numbers reference v26.

### `/quant` — alpha, signals, indicators, decision (Chrit)

#### `/quant/indicators.py`

| Function | Line | Note |
| --- | --- | --- |
| `calc_pivot` | 127 | Classic floor pivot. Pure. |
| `calc_developing_pivot` | 134 | Multi-timeframe pivot. Pure. |
| `get_winter_levels` | 159 | Aggregator over D/W/M pivots. |
| `calc_adr` | 162 | Average Daily Range. |
| `calc_atr_wilder` | 178 | Wilder-smoothed ATR. |
| `calc_reach` | 186 | Day's range used vs ADR. |
| `calc_stochastic` | 197 | K%, D%, smoothed. |
| `calc_ma_system` | 263 | EMA/SMA ribbon. |
| `calc_vwap` | 405 | VWAP + 1σ/2σ bands. |
| `calc_mr_ms` | 445 | Pivot mid-range / mid-support helper. |
| `get_vwap_zone` | 1809 | Maps price to VWAP zone. |
| `calc_vr` | 2057 | Volatility ratio. |
| `calc_rw` | 2063 | Realized weekly. |
| `calc_vwap_direction` | 2152 | Slope of recent VWAP. |
| `calc_rw_status` | 2987 | Categorize realized weekly. |

#### `/quant/probability.py`

| Function | Line | Note |
| --- | --- | --- |
| `find_cz` | 450 | Consolidation-zone detection. |
| `calc_prob_hl` | 472 | High/low touch probability. |
| `calc_level_probs` | 481 | Per-level touch probabilities. |
| `calc_prob_accuracy` | 514 | Probability calibration metric. |
| `calc_step_probs` | 603 | Step-cascade probabilities (rolling). |
| `calc_step_from_touch_probs` | 649 | Step-cascade from touch probs. |
| `calc_matrix_probs` | 660 | Cross-tabulation matrix. |
| `calc_matrix_steps` | 667 | Matrix step probabilities. |
| `calc_step_count` | 2087 | How many steps from current price. |
| `calc_nearest_pivot` | 2099 | Closest pivot lookup. |
| `calc_live_probs` | 2113 | Probability of next-step move. |

#### `/quant/smc.py`

| Function | Line | Note |
| --- | --- | --- |
| `find_structure_swings` | 748 | Fractal swings (impulse / retrace). |
| `find_impulse_move` | 808 | Multi-swing impulse validation. |
| `calc_fib_zones` | 843 | Fib retracement zones. |
| `calc_fib_touch_prob` | 895 | Historical touch probability per Fib. |
| `build_stable_fib_table` | 921 | Stable multi-tool Fib reference table. |
| `detect_trend` | 1051 | Trend from last two swings. |
| `detect_market_structure` | 1056 | BOS / CHoCH detection. |
| `mtf_trend` | 1254 | Multi-timeframe trend stack. |

#### `/quant/ict.py`

| Function | Line | Note |
| --- | --- | --- |
| `ict_detect_fvg` | 1274 | Fair Value Gap scan + mitigation flag. |
| `ict_detect_ob` | 1329 | Order Block scan. |
| `ict_detect_demand_supply` | 1387 | Demand / supply zones. |
| `ict_find_confluence` | 1463 | Multi-tool confluence clustering. |
| `ict_detect_liquidity_levels` | 1488 | Equal-highs / equal-lows liquidity. |
| `ict_scan_all` | 1611 | One-call ICT aggregator. |

#### `/quant/volume.py`

| Function | Line | Note |
| --- | --- | --- |
| `calc_vrvp` | 1694 | Volume Range Volume Profile. |
| `calc_volume_all` | 3315 | MFI, OBV, spike flags. |
| `analyze_volume_v2` | 3415 | Divergence, delta-momentum, exhaustion. (UI-color side effect to be stripped.) |

#### `/quant/signals.py`

| Function | Line | Note |
| --- | --- | --- |
| `gen_quick_edge` | 671 | Quick directional edge string. |
| `gen_one_line_summary` | 710 | One-line summary builder. |
| `generate_hint` | 1819 | Confidence bucketing (High/Med/Low). |
| `score_signal` | 1825 | Multi-factor alpha ranking. |
| `get_context` | 1856 | Context string for current price. |
| `calc_anti_chase` | 1864 | Anti-chase buffer / penalty. |
| `calc_td_sequential` | 1871 | TD Sequential 1–9 / 1–13. |
| `td_multi_tf` | 2030 | TD across timeframes. |
| `map_confidence` | 2169 | Confidence-percent → label. |
| `get_chase_adaptive` | 2282 | Adaptive chase threshold. |
| `detect_market_mode` | 2300 | Regime classifier (range / trend / news). |
| `scan_sniper_setup` | 2425 | Sniper-entry setup detector. |
| `scan_flow_setup` | 2543 | Flow-setup detector. |
| `build_scenario_plan` | 2751 | Build BUY/SELL/WAIT scenarios. |

#### `/quant/decision.py`

| Function | Line | Note |
| --- | --- | --- |
| `ai_decision_engine` | 2808 | Final BUY / SELL / WAIT score and rationale. The pipeline's terminal Quant function. |

#### `/quant/backtest.py` — **NEW** (Phase 2 gap)

Replays historical OHLCV through `ai_decision_engine`, routes synthetic fills through `workflow.paper_trading.SimulatedBroker`, summarizes with `risk.metrics.calc_full_trade_stats`. Walk-forward windows configurable.

---

### `/engineering` — data, infra, execution (Dante)

#### `/engineering/mt5_client.py`

| Function | Line | Note |
| --- | --- | --- |
| `ensure_mt5` | 73 | **Absorbs the current line 70–71 module-level init.** Becomes idempotent and lazy. |
| `get_ohlcv` | 98 | OHLCV fetch, dedup-on-time, null guard. |
| `get_daily_ohlcv` | 106 | Daily fetch. |
| `get_weekly_ohlcv` | 114 | Weekly fetch. |
| `get_monthly_ohlcv` | 121 | Monthly fetch. |
| `get_tf_data` | 3308 | Generic TF fetch for live volume monitor. |

After this module exists, `grep -r "import MetaTrader5" .` must return exactly one hit (this file). All other code talks to MT5 through these functions.

#### `/engineering/execution.py`

| Function | Line | Note |
| --- | --- | --- |
| `execute_trade` | 3030 | Order placement. Will gain a precondition call into `risk.kill_switch.check()` and `risk.exposure.check()`. |
| `get_positions` | 3102 | Open positions list. |
| `close_pos` | 3105 | Manual close. |
| `get_mt5_deal_history` | 3154 | 30-day deal pull. |

#### `/engineering/persistence.py`

| Function | Line | Note |
| --- | --- | --- |
| `load_log` | 2993 | Read `winter_trade_log.json`. |
| `save_trade_log` | 3009 | Append on trade close. |

#### `/engineering/cache.py` — **NEW**

Shared OHLCV cache. Replaces ad-hoc per-fetch latency. Optional in v1 (can be a no-op TTL dict).

---

### `/risk` — governance, sizing, kill switch (Vix)

#### `/risk/sizing.py`

| Function | Line | Note |
| --- | --- | --- |
| `lot_size_calc` | 3297 | Fixed-fractional lot size from `ACCOUNT_BALANCE` and `RISK_PERCENT`. |

#### `/risk/stops.py`

| Function | Line | Note |
| --- | --- | --- |
| `calc_atr_stop` | 469 | ATR-based stop / floor. |
| `calc_stop_hunt` | 2637 | Detect stop-hunt zones. |
| `calc_exec_rr_guide` | 2725 | Risk-reward target guide. |

Note: the dynamic SL/TP logic at lines 2513–2525 (ATR + Fib) and 2606–2616 (harmonic) is *inline inside* `scan_sniper_setup` / `scan_flow_setup`. It moves with those scanners initially (into `quant/signals.py`), then in a follow-up pass extracts into pure helpers in `risk/stops.py`.

#### `/risk/metrics.py`

| Function | Line | Note |
| --- | --- | --- |
| `calc_full_trade_stats` | 3183 | Win rate, profit factor, expectancy, Sharpe, MaxDD, consecutive wins/losses. |

#### `/risk/news_filter.py`

| Function | Line | Note |
| --- | --- | --- |
| `check_news_filter` | 2187 | High-impact news blackout (DANGER / CAUTION). |

#### `/risk/regime.py`

| Function | Line | Note |
| --- | --- | --- |
| `detect_volatility_regime` | 2264 | EXTREME / HIGH / NORMAL classifier. |

#### `/risk/kill_switch.py` — **NEW**

Tracks realized PnL since broker-local 00:00. Halts new entries when:

- `daily_loss >= MAX_DAILY_LOSS` (configurable, default 3 × `RISK_PERCENT`)
- `consecutive_losses >= MAX_CONSEC_LOSSES` (default 4)
- Manual override flag set in sidebar

Exposes `check() -> KillSwitchState` and `force_flat()` callable. Wired as a precondition into `engineering/execution.py::execute_trade`.

#### `/risk/exposure.py` — **NEW**

Concurrent-position cap and gross-notional ceiling. `check(intended_lot) -> bool`.

#### `/risk/var.py` — **NEW**

Historical VaR and CVaR over a trade-PnL series. Used by `risk/monte_carlo.py` and `portfolio/reporting.py`.

#### `/risk/monte_carlo.py` — **NEW** (Phase 3 gap)

Bootstrap PnL distribution from backtest output. Crash-replay runner for 2008, 2015 CHF, 2020 Mar, 2022 LDI.

---

### `/portfolio` — allocation, sessions, reporting, compliance (Pocket)

#### `/portfolio/session.py`

| Function | Line | Note |
| --- | --- | --- |
| `calc_session_status` | 2069 | Tokyo / London / NY session detection. |
| `calc_time_status` | 2175 | Trading-hour status. |

#### `/portfolio/reporting.py`

The Streamlit blocks at lines 3697–3703 (risk dashboard), 5253–5356 (trade journal + per-direction stats), and 5339–5356 (equity-curve sparkline) become functions here that the dashboard imports. They consume data from `risk/metrics.py`, not raw MT5.

#### `/portfolio/allocation.py` — **NEW**

Multi-strategy allocator. Each strategy registers with `(name, enabled_flag, capital_weight, decision_fn)`. The dashboard's "fire button" path becomes `allocator.route(signals) -> orders -> kill_switch.check() -> exposure.check() -> execute_trade(...)`.

#### `/portfolio/compliance.py` — **NEW**

Trading-hour rules, instrument whitelist, jurisdictional flags. Returns `Allow / Deny / Warn`.

---

### `/workflow` — pipeline orchestration

#### `/workflow/pipeline.py` — **NEW**

The 6-phase systematic-trading workflow as 6 stage functions in one orchestrator. This is the centerpiece of the user's step 2 ("encode the 6-phase workflow directly into module pipelines"). Pseudocode skeleton:

```python
def phase1_data_preparation(symbol, settings) -> MarketData:
    """Idea Generation & Data Prep.
    Calls engineering.mt5_client.{get_ohlcv, get_daily_ohlcv, get_weekly_ohlcv, get_monthly_ohlcv, get_tf_data}.
    Returns a MarketData bundle: df_h4, df_d, df_w, df_m, current_price.
    """

def phase2_alpha_research(data: MarketData, settings) -> Signals:
    """Alpha Research.
    Runs quant.indicators, quant.smc, quant.ict, quant.probability, quant.volume, quant.signals.
    Terminates with quant.decision.ai_decision_engine.
    Returns Signals: direction, entry, sl, tp, score, rationale.
    """

def phase3_risk_assessment(signals: Signals, data: MarketData, settings) -> RiskVerdict:
    """Risk Assessment & Stress Testing.
    Checks risk.kill_switch, risk.exposure, risk.news_filter, risk.regime.
    Computes risk.sizing.lot_size_calc.
    Returns RiskVerdict: allow / block, reason, sized_lot, optional VaR snapshot.
    """

def phase4_forward_testing(signals: Signals, verdict: RiskVerdict, settings, broker) -> Fill | None:
    """Paper / Forward Testing.
    If settings.mode == PAPER, broker is workflow.paper_trading.SimulatedBroker.
    If settings.mode == LIVE, broker is engineering.execution (live MT5 wrapper).
    Returns Fill or None if skipped.
    """

def phase5_production(fill: Fill, settings) -> Position | None:
    """Production / Capital Allocation.
    Routes the fill through portfolio.allocation (which decides whether and how much of the firm's capital
    is allocated to this strategy right now).
    """

def phase6_monitoring(position: Position, fill: Fill, settings) -> None:
    """Monitoring & Rebalancing.
    Writes workflow.monitor.volume_monitor_log entry.
    Updates engineering.persistence.save_trade_log when position closes.
    Triggers risk.kill_switch.force_flat if drawdown thresholds tripped between dashboard refreshes.
    """

def run_pipeline(symbol, settings, broker) -> PipelineResult:
    data    = phase1_data_preparation(symbol, settings)
    signals = phase2_alpha_research(data, settings)
    verdict = phase3_risk_assessment(signals, data, settings)
    if not verdict.allow:
        return PipelineResult(skipped=True, reason=verdict.reason)
    fill     = phase4_forward_testing(signals, verdict, settings, broker)
    position = phase5_production(fill, settings)
    phase6_monitoring(position, fill, settings)
    return PipelineResult(position=position, fill=fill, signals=signals, verdict=verdict)
```

The Streamlit dashboard becomes a thin caller: build `Settings` from sidebar, pick broker per mode, call `run_pipeline`, render outputs.

#### `/workflow/paper_trading.py` — **NEW** (Phase 4 gap)

`SimulatedBroker` mirroring the `execute_trade` interface but writing to `paper_trade_log.json` instead of live MT5.

#### `/workflow/monitor.py`

Sole writer of `volume_monitor_log.json`. Plus health checks (broker latency, last-bar staleness).

#### `/workflow/kill_switch_loop.py` — **NEW**

Background daemon polling `risk.kill_switch` every N seconds. Forces flat if a trip is detected between dashboard refreshes (the existing 30 s rerender is too slow for a real kill switch).

---

### Items that do NOT move to a team package

| Item | Destination | Reason |
| --- | --- | --- |
| `ensure_mt5` module-level call (lines 70–71) | **Removed**; called lazily by `engineering.mt5_client.ensure_mt5` instead. | Defuse import-time side effect. |
| `colored, G, R, Cy, Y, Go, Ice, Gy, md` (lines 85–93) | `ui/colors.py` and `ui/markdown.py` | Pure UI helpers. |
| `C` color palette (lines 61–68) | `ui/palette.py` | UI concern. |
| `get_defs_string` (line 2291) | `ui/legend.py` | UI helper. |
| `st.set_page_config`, all CSS (lines 3573–3597) | `app.py` (the new entry point) | Streamlit-specific. |
| Sidebar block (lines 3602–3623) | `app.py` building a `Settings` instance | Streamlit-specific. |
| Main dashboard body (lines 3629–end) | `app.py` calling `workflow.pipeline.run_pipeline` plus `portfolio.reporting` widgets | Streamlit-specific. |

---

## 3. Target tree (xtrade/ nested layout)

```
D:\Xtrade
  app.py                              NEW  Streamlit entry: sidebar -> Settings -> pipeline -> reporting
  xtrade
    __init__.py                       (exists, empty)
    config.py                         NEW  Settings dataclass + defaults from current globals
    quant
      __init__.py                     (exists)
      indicators.py
      probability.py
      smc.py
      ict.py
      volume.py
      signals.py
      decision.py
      backtest.py                     NEW
    engineering
      __init__.py                     (exists)
      mt5_client.py
      execution.py
      persistence.py
      cache.py                        NEW
    risk
      __init__.py                     (exists)
      sizing.py
      stops.py
      metrics.py
      news_filter.py
      regime.py
      kill_switch.py                  NEW
      exposure.py                     NEW
      var.py                          NEW
      monte_carlo.py                  NEW
    portfolio
      __init__.py                     (exists)
      session.py
      reporting.py
      allocation.py                   NEW
      compliance.py                   NEW
    workflow
      __init__.py                     (exists)
      pipeline.py                     NEW  (the 6-phase orchestrator)
      paper_trading.py                NEW
      monitor.py
      kill_switch_loop.py             NEW
    ui                                NEW subpackage
      __init__.py
      palette.py                      The C dict
      colors.py                       colored, G, R, Cy, Y, Go, Ice, Gy
      markdown.py                     md()
      legend.py                       get_defs_string
  tests
    __init__.py                       (exists)
    quant                             (exists)
    engineering                       (exists)
    risk                              (exists)
    portfolio                         (exists)
    workflow                          NEW
  legacy
    gold_ai_pro_v4_1_v26.py           (already in place)
    app_original_2026-04-01.py
    snapshots                         (1)-(25) + x_dup_of_v26
  volume_monitor_log.json
  winter_trade_log.json
  ORG_FRAMEWORK.md
  MIGRATION_PLAN.md                   this file
```

**Skeleton additions:** the existing `xtrade/{quant, engineering, risk, portfolio, workflow}` packages and matching `tests/` subpackages are kept as-is from the previous session. Stage 0 only adds the missing pieces: `xtrade/config.py`, `xtrade/ui/`, and `tests/workflow/`.

Imports use the form `from xtrade.risk.kill_switch import check` etc. The new top-level `app.py` does `from xtrade.workflow.pipeline import run_pipeline`.

---

## 4. Execution order

Each step ends with a working `streamlit run app.py`. No big-bang.

**Stage 0 — Foundation** (pre-extraction)

1. Add `xtrade/ui/` subpackage and `tests/workflow/` subpackage (the only skeleton gaps).
2. Create `xtrade/config.py` with a `Settings` dataclass populated from current globals.
3. Create `legacy_main.py` as a copy of `gold_ai_pro_v4_1 (26).py` at repo root — this becomes the file we incrementally hollow out. The original v26 stays untouched in `legacy/`.

**Stage 1 — Engineering core** (most foundational; defuses side effects)

5. `engineering/mt5_client.py` — move all MT5 fetchers. Remove module-level `mt5.initialize()` from `legacy_main.py`. Have `legacy_main.py` import the new names and re-export them so existing inline calls in the UI keep working.
6. `engineering/persistence.py` — move `load_log`, `save_trade_log`.
7. `engineering/execution.py` — move `execute_trade`, `get_positions`, `close_pos`, `get_mt5_deal_history`.
8. **Verify:** `streamlit run legacy_main.py` still works. Dashboard parity with v26.

**Stage 2 — Quant core** (pure functions, lowest risk)

9. `quant/indicators.py` — move 15 indicator functions.
10. `quant/probability.py` — move 11 probability functions.
11. `quant/smc.py` — move 8 SMC functions.
12. `quant/ict.py` — move 6 ICT functions.
13. `quant/volume.py` — move 3 volume functions.
14. `quant/signals.py` — move 14 signal/scenario functions.
15. `quant/decision.py` — move `ai_decision_engine`.
16. **Verify:** dashboard parity. Spot-check 3 signals against v26 output.

**Stage 3 — Risk existing pieces**

17. `risk/sizing.py`, `risk/stops.py`, `risk/metrics.py`, `risk/news_filter.py`, `risk/regime.py` — move the 7 existing functions.
18. **Verify:** dashboard parity.

**Stage 4 — Portfolio existing pieces**

19. `portfolio/session.py` — move `calc_session_status`, `calc_time_status`.
20. `portfolio/reporting.py` — extract the risk-dashboard and trade-journal Streamlit blocks as render functions.
21. **Verify:** dashboard parity.

**Stage 5 — UI helpers + entry point**

22. `ui/{palette, colors, markdown, legend}.py` — move pure UI helpers.
23. New `app.py` (root) — re-create the Streamlit entry point as a thin caller of `workflow.pipeline.run_pipeline` plus `portfolio.reporting` widgets. The new `app.py` does NOT have the same content as the legacy `app.py` we moved to `legacy/`; it's a fresh, much shorter entry point.
24. **Verify:** `streamlit run app.py` works. `legacy_main.py` deletable after parity check.

**Stage 6 — Workflow orchestrator**

25. `workflow/pipeline.py` — implement the 6 stage functions wrapping calls into quant / engineering / risk / portfolio.
26. **Verify:** the dashboard's signal output is byte-identical (modulo formatting) to a direct call to `run_pipeline(...)`.

**Stage 7 — Risk gap fills (raises the floor)**

27. `risk/kill_switch.py` — daily-loss limit + consecutive-loss halt + manual override.
28. `risk/exposure.py` — concurrent-position cap + gross notional ceiling.
29. Wire both into `engineering/execution.execute_trade` as preconditions.
30. **Verify:** kill-switch end-to-end test in paper mode (after stage 8).

**Stage 8 — Paper trading + allocator**

31. `workflow/paper_trading.py` with `SimulatedBroker`.
32. Sidebar gains `MODE = LIVE | PAPER` toggle in `Settings`.
33. `portfolio/allocation.py` with single-strategy allocator (one strategy registered = current setup).

**Stage 9 — Backtest + Monte Carlo + VaR**

34. `quant/backtest.py` — walk-forward harness over historical OHLCV.
35. `risk/var.py` — historical VaR / CVaR.
36. `risk/monte_carlo.py` — bootstrap + crash replays.

**Stage 10 — Background safety**

37. `workflow/kill_switch_loop.py` — out-of-process daemon.
38. `portfolio/compliance.py` — trading-hour rules + instrument whitelist.

**Stage 11 — Tests** (interleaved earlier when practical)

39. Golden-value tests in `tests/quant/`, `tests/risk/`, `tests/engineering/`, `tests/portfolio/`, `tests/workflow/` pinning numeric outputs against `legacy/gold_ai_pro_v4_1_v26.py`.

**Stage 12 — Cleanup**

40. Delete `legacy_main.py`. Update `ORG_FRAMEWORK.md` paths from `xtrade/...` to root packages.

---

## 5. Verification gates

Each gate must pass before moving to the next stage.

| Gate | How to check |
| --- | --- |
| Import-clean | `python -c "import quant, engineering, risk, portfolio, workflow"` succeeds with MT5 not running. |
| Single MT5 importer | `grep -r "import MetaTrader5" .` returns exactly one path (`engineering/mt5_client.py`). |
| Dashboard parity | Manual spot-check: open `streamlit run app.py`, compare signal direction, score, lot size, news status against the same prompt run on `legacy/gold_ai_pro_v4_1_v26.py` on the same MT5 account / same minute. |
| Numeric parity (per stage) | Pytest golden-value tests under `tests/`. Each Quant function has at least one fixture pinned against v26 output. |
| Kill switch | In paper mode, set `MAX_DAILY_LOSS` to a tiny value, force two losing fills via SimulatedBroker, confirm the next `execute_trade` call is rejected and the dashboard surfaces a red banner. |
| Backtest sanity | Run harness over 6 months of GOLD H4. `calc_full_trade_stats` on backtest fills produces numbers in the same order of magnitude as live `winter_trade_log.json`. |
| Monte Carlo sanity | 10 000 bootstrap iterations on flat-PnL fixture → 5% VaR ≈ 0. On known historical drawdown fixture → MaxDD across sims brackets the realized value. |

---

## 6. Risks & known unknowns

- **No test harness exists today.** The parity check during stages 1–6 is manual. Worst case is a silent numeric regression in an indicator that nobody notices for weeks. Mitigation: stages 2 and onwards add golden-value tests *as they extract*, not after.
- **Globals reassigned by sidebar.** Functions currently read `LOOKBACK`, `K_FLOOR`, `GATE_THR`, etc. as module globals that the sidebar reassigns. After extraction, those reassignments stop working unless every callee is converted to read from `Settings`. The transitional pattern: each new module accepts the relevant value as a keyword arg with a default that reads the legacy global. Then the dashboard call sites stop relying on globals.
- **Color palette mixed into a Quant function.** `analyze_volume_v2` references the `C` dict for output color tags. The first extraction keeps `from ui.palette import C` to keep behavior identical; the later cleanup removes color from the Quant output and pushes it into the UI layer.
- **`mt5_client.ensure_mt5()` becoming the single init point** means the dashboard must call it once before the first fetch. Easy to forget. Pattern: each fetcher in `mt5_client.py` calls `_ensure()` internally, idempotent.
- **`legacy_main.py` as the hollowed-out staging file** keeps the dashboard runnable during the transition. The risk is that someone edits it thinking it's the canonical source. Mitigation: a banner comment at the top stating "TEMPORARY — DO NOT ADD NEW CODE HERE", and it's deleted at stage 12.

---

## 7. Out of scope for this plan

- Rewriting any decision logic. Extraction preserves behavior.
- Replacing Streamlit with another UI framework.
- Replacing MT5 with another broker SDK.
- Multi-symbol expansion (the allocator allows it but only one strategy is registered initially).
- ML alpha layer.
