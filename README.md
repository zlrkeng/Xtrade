# Xtrade

A high-risk gold trading system organized along the four-team / six-phase
framework of a modern prop trading firm. The math is a thin Python layer
over MetaTrader 5; the operational surface (kill switch, allocator,
compliance, paper trading, backtest, Monte Carlo) is the value-add.

Originally a 4,797-line monolithic Streamlit script
(`gold_ai_pro_v4_1 (26).py`); refactored over Stage 0-7+ into 30+ team-aligned
modules under `xtrade/`, with a 58-case golden-value test suite pinning the
math against the original. The legacy file is preserved untouched at
`legacy/gold_ai_pro_v4_1_v26.py`.

## Quick start

```powershell
# Run the dashboard (default entry)
streamlit run app.py
# → http://localhost:8501

# Run the trading pipeline once, programmatically
python -m xtrade.workflow.pipeline

# Backtest the strategy over the last 500 H4 bars
python -m xtrade.quant.backtest 500

# Bootstrap Monte Carlo over the backtest's PnL series
python -m xtrade.risk.monte_carlo --bars 500 --n-sims 10000

# Replay the strategy through a historical crisis
python -m xtrade.risk.crash_replay yen_intervention_oct_2024
python -m xtrade.risk.crash_replay all              # every named window
python -m xtrade.risk.crash_replay list             # show available windows

# Background kill-switch daemon (run in a separate terminal)
python -m xtrade.workflow.kill_switch_loop                          # 30s polling, LIVE
python -m xtrade.workflow.kill_switch_loop --mode PAPER --interval 10
python -m xtrade.workflow.kill_switch_loop --once                   # cron-friendly

# Paper trading from the CLI
python -m xtrade.workflow.paper_trading list
python -m xtrade.workflow.paper_trading open BUY 4500 4480 4540 0.05
python -m xtrade.workflow.paper_trading close 900000

# Allocator demo (3 strategies with different conviction filters)
python -m xtrade.portfolio.allocation

# Run the golden-value test suite (~3s, must stay green after any refactor)
python -m tests.run_all
```

## Architecture

Four team packages plus a workflow package and a UI helper package:

```
xtrade/
  config.py                 Settings dataclass: every tunable in one place
  engineering/              "Dante" — data + infra + broker connectivity
    mt5_client.py             ensure_mt5, get_ohlcv, get_*_range, TF_MAP
    execution.py              execute_trade, close_pos, get_positions  (gates: kill switch, exposure, compliance)
    persistence.py            load_log, save_trade_log (atomic JSON append)
  quant/                    "Chrit" — alpha research
    indicators.py             pivots, ADR, ATR, stochastic, MA system, VWAP, ...
    probability.py            level/step/matrix touch probabilities, live adj
    smc.py                    structure swings, impulse, Fib zones, BOS/CHoCH
    ict.py                    FVG, OB, Demand/Supply, liquidity, confluence
    volume.py                 VRVP, calc_volume_all, analyze_volume_v2
    signals.py                score_signal, generate_hint, market_mode, scenarios
    decision.py               ai_decision_engine (terminal verdict)
    backtest.py               walk-forward harness, SL/TP monitor, paper broker
  risk/                     "Vix" — governance
    sizing.py                 lot_size_calc
    stops.py                  ATR stops, stop_hunt, exec_rr_guide
    metrics.py                calc_full_trade_stats + per-strategy split
    news_filter.py            DANGER/CAUTION/CLEAR window
    regime.py                 EXTREME/HIGH/NORMAL/LOW volatility classifier
    kill_switch.py            check + force_flat + persistent override
    exposure.py               concurrent position cap, gross notional ceiling
    var.py                    historical VaR / CVaR
    monte_carlo.py            bootstrap_simulation, equity curve sims
    crash_replay.py           NAMED_CRASHES + replay through historical windows
  portfolio/                "Pocket" — capital allocation + compliance
    session.py                trading session detection (Sydney/Tokyo/London/NY)
    allocation.py             Allocator: N strategies × weights → AllocatorDecision
    compliance.py             whitelist/blacklist/hours/weekdays/max-trades
  ui/                       UI helpers shared across the dashboard
    palette.py, colors.py, markdown.py, legend.py
  workflow/                 cross-team orchestration
    pipeline.py               6-phase orchestrator: data → signal → risk → broker → portfolio → monitor
    paper_trading.py          SimulatedBroker (matches execute_trade signature)
    kill_switch_loop.py       background daemon, force-flat on trip
app.py                      Streamlit dashboard (the renamed legacy_main.py after extraction)
tests/                      59 golden-value cases covering 95% of the Quant surface
legacy/                     original gold_ai_pro_v4_1 (26).py + numbered snapshots
```

## Risk gates (every fill flows through all of these)

Every `execute_trade` call — whether from the dashboard's inline FIRE button,
the 🤖 Fire via Pipeline button, the kill-switch daemon, or programmatic use
of `run_pipeline()` — runs the same precondition chain before any order
reaches MT5:

1. **Runtime override** — has someone called `force_flat()` this session, or
   is `kill_switch_state.json` present from a prior trip? Block if so.
2. **Kill switch** — daily realized loss, consecutive losing trades, or
   manual override checked in sidebar.
3. **Exposure cap** — concurrent position count, gross notional ceiling.
4. **Compliance** — instrument whitelist/blacklist, trading hours,
   weekdays, max trades per UTC day.

Each gate returns `🚫 <gate>: <reason>` if it fires; the order never reaches
MT5. Paper trading runs the same chain against `paper_trade_log.json` so the
kill switch can be exercised end-to-end without live capital.

## Six-phase pipeline

`xtrade.workflow.pipeline.run_pipeline()` orchestrates the framework's six
systematic phases:

| Phase | Function | What it does |
| --- | --- | --- |
| 1. Data Prep | `phase1_data_preparation` | Fetch H4/D/W/M OHLCV via `mt5_client` |
| 2. Alpha Research | `phase2_alpha_research` | Pivot + ATR + market structure + score_signal + generate_hint |
| 3. Risk Assessment | `phase3_risk_assessment` | News blackout + vol regime + lot sizing |
| 4. Forward Testing | `phase4_forward_testing` | Route through broker (live or `SimulatedBroker`) |
| 5. Production | `phase5_production` | Capital allocation (pass-through; allocator wires in here) |
| 6. Monitoring | `phase6_monitoring` | Structured snapshot for downstream logging |

The dashboard shows the pipeline's verdict in the **🤖 PIPELINE VERDICT**
expander at the top; the **🤖 Fire via Pipeline** button runs phases 1-6
end-to-end with the active mode's broker.

## Sidebar controls (Streamlit)

```
⚙️ SETTINGS
  Symbol             ─ default GOLDm#
  Execution Mode     ─ LIVE | PAPER  (routes execute_trade through the right broker)
  Winter Options     ─ lookback, K-floor, account balance, risk %, gate, etc.

🚫 RISK LIMITS
  Max Daily Loss              ─ kill switch trip threshold (default 3× risk budget)
  Max Consecutive Losses      ─ kill switch trip count (default 4)
  Max Concurrent Positions    ─ exposure cap (default 3)
  Manual Kill Switch          ─ checkbox: halts all new orders
  ⚡ Emergency halt
    🔴 FORCE FLAT             ─ closes every open position + sets persistent override
    🔓 Clear Override         ─ (visible when tripped) resume trading

🛡️ COMPLIANCE
  Preset                      ─ Permissive | London-NY | London | NY | Gold-only
                                | Forex-majors | Conservative
  ✓/🚫 status                  ─ live "would this symbol be allowed right now?"
```

All settings push into `xtrade.config.DEFAULTS` so the pipeline, daemon, and
backtester all see the same values.

## Operational playbook

**Start a session.**

```powershell
streamlit run app.py
# (in a second terminal, for unattended safety:)
python -m xtrade.workflow.kill_switch_loop --interval 10 --log-file daemon.log
```

**See if today's signal fires.** Open the dashboard, expand
**🤖 PIPELINE VERDICT**. If `verdict.allow == True` and direction is BUY/SELL,
the strategy has conviction. Click **🤖 Fire via Pipeline** to route through
all six phases.

**Verify a strategy change didn't regress the math.**

```powershell
python -m tests.run_all
```

7 files / 59 cases / 0 failed = no regression. Anything else, the output
names the exact key path that moved.

**Stress-test before live deployment.**

```powershell
python -m xtrade.quant.backtest 1000               # last 1000 H4 bars
python -m xtrade.risk.monte_carlo --bars 1000 --ruin 5000 --n-sims 10000
python -m xtrade.risk.crash_replay all
```

The backtester walk-forwards through historical OHLCV; Monte Carlo bootstraps
the resulting PnL distribution; crash-replay runs the strategy through named
crisis windows (COVID, Russia invasion, LDI, SVB, etc.). All three use the
same `SimulatedBroker` under the hood.

**Tune the kill switch.** Sidebar → 🚫 RISK LIMITS. Lower **Max Daily Loss**
to test stricter halts in paper mode (set MODE=PAPER, fire losing trades
through the pipeline, watch the banner flip red).

**Halt everything immediately.** Sidebar → ⚡ Emergency halt → **🔴 FORCE FLAT**.
Closes every open position and writes `kill_switch_state.json`, which both
the dashboard and the daemon respect. Persists across Streamlit restarts.
Click **🔓 Clear Override** to resume.

**Switch between live and paper analytics.** In **📈 TRADE HISTORY &
STATISTICS**, check **Show paper log breakdown**. The per-strategy table and
the Monte Carlo widget below it both flip to `paper_trade_log.json`.

## Tag conventions for the per-strategy stats

Each fill carries a `strategy` tag, surfaced in the **🏷️ PER-STRATEGY
BREAKDOWN** table:

| Tag | Source |
| --- | --- |
| `dashboard_inline` | The inline FIRE button in the order panel |
| `pipeline` | The 🤖 Fire via Pipeline button |
| `backtest` | Every fill generated by `xtrade.quant.backtest` |
| `default` | Untagged historical fills + any future caller that forgets to specify |

`calc_per_strategy_stats(trade_log_file)` returns `{tag: stats_dict}` for any
log, programmatically.

## Configuration

`xtrade/config.py` defines a `Settings` dataclass with every tunable in one
place. The dashboard sidebar mutates the module-level `DEFAULTS` instance so
all downstream consumers (pipeline, daemon, backtester) see the live values.

Key fields:

```python
symbol                      # "GOLDm#"
timeframe                   # "H4" (string; mt5_client maps to mt5.TIMEFRAME_*)
bars                        # 2000  (default fetch size)
account_balance, risk_percent
max_daily_loss              # None → auto = 3 × risk_percent × balance / 100
max_consec_losses           # 4
max_concurrent_positions    # 3
max_gross_notional_mult     # 10.0 × account_balance = $100k notional cap
trade_log_file              # "winter_trade_log.json"
paper_trade_log_file        # "paper_trade_log.json"
kill_switch_state_file      # "kill_switch_state.json"
manual_kill_switch          # False
```

## Tests

```
tests/
  _helpers.py             load_ohlcv, load_expected, close_enough, TestRunner
  run_all.py              discover + run every test_*.py
  fixtures/
    _generate.py          regenerate OHLCV snapshot + expected outputs
    ohlcv_{h4,d,w,m}.json input fixtures (600 H4 / 300 D / 60 W / 36 M)
    expected_*.json       per-module golden outputs
  quant/
    test_indicators.py      16 cases (calc_pivot through calc_rw_status)
    test_probability.py     11 cases (find_cz through calc_live_probs)
    test_smc.py              7 cases (find_structure_swings through build_stable_fib_table)
    test_ict.py              6 cases (every ICT function)
    test_volume.py           4 cases (vrvp + volume_all + analyze_v2 + uint64 regression)
    test_signals.py         14 cases (score_signal through build_scenario_plan)
    test_decision.py         1 case (ai_decision_engine, synthetic input)
```

Total: 59 golden-value cases across 7 Quant files, plus the Section 1-4
upgrade suites (`matrix`, `dd_circuit`, `health`, `secure_io`, `auth`,
`page`, `config_validation`, `log_rotation`, `news_filter`, `session` and
the existing risk/portfolio/workflow suites) — **25 test files in total**,
run together via `python -m tests.run_all`.

Clock-dependent functions (`check_news_filter`, `calc_session_status`,
`calc_time_status`) are no longer skipped — each takes a `_now_utc` test
seam and is branch-covered. Still skipped: `mtf_trend`, `td_multi_tf`
(broker-dependent — need a live MT5 connection).

**Regenerate fixtures when intentional math changes:**

```powershell
python -m tests.fixtures._generate
python -m tests.run_all              # verify the new baseline
git diff tests/fixtures/             # eyeball what moved
```

## Companion docs

- [ORG_FRAMEWORK.md](ORG_FRAMEWORK.md) — the four-team / six-phase framework,
  function-by-function mapping from `gold_ai_pro_v4_1 (26).py` to the new
  team-aligned modules. Built as a NotebookLM source.
- [MIGRATION_PLAN.md](MIGRATION_PLAN.md) — the staged refactor plan
  (Stage 0-12) that ran from monolith → current state.
- [tests/README.md](tests/README.md) — how the golden-value suite works
  and how to extend it.

## What's deliberately not done

- **No automatic strategy tuning.** The strategy itself (the
  `score_signal` + `ai_decision_engine` chain) is identical to v26.
  Refactor preserved math.
- **No production credentials handling.** MT5 login is configured via the
  user's MetaTrader 5 terminal; the codebase never reads broker credentials
  from environment variables.
- **No multi-broker.** Only MetaTrader 5. Adding another broker means
  implementing the same call shape in a new `engineering/<broker>_client.py`
  module.
- **No web deployment.** Streamlit runs locally; no Docker, no
  cloud config. The dashboard binds 0.0.0.0:8501 by default, accessible on
  the LAN, but no auth layer ships.
- **No full panel extraction.** `app.py` is ~2400 lines of inline Streamlit
  rendering plus the new Pipeline Verdict / Per-strategy / MC widgets. A
  full rewire into `portfolio/reporting.py` would collapse this; deferred as
  optional code-hygiene work.
