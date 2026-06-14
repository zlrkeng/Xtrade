# Xtrade — Organizational Framework and Codebase Map

Status: living document. Last updated 2026-05-17.

This document maps the four-team / six-phase operating model of a modern high-risk proprietary trading firm onto the current Xtrade codebase (a Streamlit-based gold trading AI built on MetaTrader 5). It identifies which capabilities already exist, where each capability lives in code, and which capabilities are gaps that must be built. It is structured as a NotebookLM-ready source: plain ATX headings, plain pipe tables, no HTML.

Canonical source file: `gold_ai_pro_v4_1 (26).py` (approximately 5500 lines, 260 KB). All line numbers in this document reference that file unless otherwise noted.

---

## 1. Framework Summary

A lean modern high-risk asset management firm runs on six to twelve people organized into four teams. Xtrade's named owners are listed alongside each team.

| Team | Headcount | Owner | Core Responsibility |
| --- | --- | --- | --- |
| I. Quantitative and Research | 2 to 3 | Chrit | Find market inefficiencies (SMC, FVG, ICT). Design alpha. Compute Win Rate, Profit Factor, Sharpe. |
| II. Data and Engineering | 2 to 4 | Dante | Build data pipelines. Source, clean, structure data. Maintain low-latency infrastructure and broker API connectivity. |
| III. Risk Management | 1 to 2 | Vix | Independent governance. Calculate VaR. Monitor MaxDD. Enforce position-sizing matrices. Hold the kill switch. |
| IV. Portfolio Management and Compliance | 1 to 2 | Pocket | Macro capital allocation across non-correlated models. Ensure adherence to financial regulations and exchange mandates. |

Lean staffing produces agility and computational efficiency. The trade-off is that ownership boundaries must be enforced in code, because any one person can otherwise informally override another. The package layout in section 4 enforces those boundaries by making each team the sole importer of its own modules.

---

## 2. Six-Phase Systematic Trading Workflow

Every position the firm takes passes through this pipeline:

1. Idea Generation and Data Preparation. Data engineers ingest and scrub market data. Quants analyze price action and mathematical anomalies to draft core trade-logic hypotheses.
2. Alpha Research and Backtesting. Hypotheses are converted into code (Python, C++). Strategies are backtested against multi-year historical datasets to prove mathematical expectancy.
3. Risk Assessment and Stress Testing. The independent Risk team subjects each model to Monte Carlo simulations and historical crash replays to test performance under extreme liquidity shocks.
4. Paper Trading and Forward Testing. Validated strategies are deployed to a sandbox or micro-account to analyze real-world latency, execution speed, and slippage.
5. Production and Capital Allocation. The Portfolio Manager approves fund limits. Systems go fully live on high-performance execution servers via automated API deployment.
6. Monitoring and Rebalancing. Continuous evaluation. If a market regime shift renders a strategy unprofitable, the PM scales down funding, or the Risk team triggers the emergency kill switch.

---

## 3. Codebase Mapping (current state)

### 3.1 Quantitative Research Layer (Chrit)

| Capability | Function | Line |
| --- | --- | --- |
| Pivot points and daily context | `calc_pivot`, `calc_developing_pivot` | 127, 134 |
| Volatility (Wilder ATR) | `calc_atr_wilder` | 178 |
| Stochastic oscillator | `calc_stochastic` | 197 |
| Moving-average ribbon (EMA 9/21/50/200, SMA 20/50/100/200) | `calc_ma_system` | 263 |
| VWAP | `calc_vwap` | 405 |
| Structure swings (impulse vs retracement) | `find_structure_swings`, `find_impulse_move` | 748, 808 |
| ICT Fair Value Gaps | `ict_detect_fvg` | 1274 |
| ICT Order Blocks | `ict_detect_ob` | 1329 |
| ICT liquidity levels | `ict_detect_liquidity_levels` | 1488 |
| ICT confluence clustering | `ict_find_confluence` | 1463 |
| Consolidation zones | `find_cz` | 450 |
| Level touch probabilities | `calc_level_probs` | 481 |
| Step-by-step probability cascade | `calc_step_probs` | 603 |
| Probability matrix | `calc_matrix_probs` | 660 |
| Trend detection | `detect_trend` | 1051 |
| BOS and CHoCH | `detect_market_structure` | 1056 |
| Signal scoring | `score_signal` | 1825 |
| Confidence buckets | `generate_hint` | 1819 |
| Anti-chase penalty | `calc_anti_chase` | 1864 |
| Volume aggregates (MFI, OBV) | `calc_volume_all` | 3315 |
| Volume divergence and delta momentum | `analyze_volume_v2` | 3415 |
| Win Rate, Profit Factor, expectancy, Sharpe, MaxDD | `calc_full_trade_stats` | 3183 (expectancy 3242, Sharpe 3273, MaxDD 3207) |
| AI decision engine (final bull / bear / neutral score) | `ai_decision_engine` | 2808 |

Quant gaps: no historical backtest harness (post-trade stats only), no walk-forward validation, no cross-validation, no ML alpha layer.

### 3.2 Data and Engineering Layer (Dante)

| Capability | Function | Line |
| --- | --- | --- |
| MT5 connection and reconnect | `ensure_mt5` | 73 |
| OHLCV fetch (any timeframe) | `get_ohlcv` | 98 |
| Daily OHLCV | `get_daily_ohlcv` | 106 |
| Weekly OHLCV | `get_weekly_ohlcv` | 114 |
| Monthly OHLCV | `get_monthly_ohlcv` | 121 |
| Multi-timeframe live data | `get_tf_data` | 3308 |
| Order execution | `execute_trade` | 3030 |
| Open positions | `get_positions` | 3102 |
| Manual position close | `close_pos` | 3105 |
| Historical deal retrieval (30-day) | `get_mt5_deal_history` | 3154 |
| Trade log load | `load_log` | 2993 |
| Trade log append | `save_trade_log` | 3009 |
| Deduplication on time | (inline guard) | 92 |
| Null-rate guards | (inline guard) | 91 |

Engineering gaps: synchronous polling only (`UPDATE_INTERVAL = 30` at line 56), no async or WebSocket streaming, no persistent OHLCV cache, no tick capture, no infrastructure-health monitor.

### 3.3 Risk Management Layer (Vix)

| Capability | Function or block | Line |
| --- | --- | --- |
| Fixed-fractional position sizing | `lot_size_calc` | 3297 |
| Per-trade risk budget | `RISK_PERCENT = 1.0` | 49 |
| Dynamic SL and TP (ATR + Fibonacci) | (inline) | 2513 to 2525 |
| Harmonic SL and TP | (inline) | 2606 to 2616 |
| Max drawdown tracking | `calc_full_trade_stats` | 3207 |
| Sharpe, Profit Factor, expectancy | `calc_full_trade_stats` | 3242, 3273 |
| Risk dashboard panel | (Streamlit block) | 3697 to 3703 |
| Equity-curve sparkline | (Streamlit block) | 5339 to 5356 |
| News blackout filter (DANGER, CAUTION) | `check_news_filter` | 2187 to 2244 |
| News DANGER hard lock-out | (inline) | 2933 |
| Volatility regime detector (EXTREME / HIGH / NORMAL) | (inline) | 3687, 3832, 5101 to 5102 |

Risk gaps (severity highest first):

- Critical. No kill switch, no daily-loss limit, no consecutive-loss halt. A bad day can compound unchecked.
- Critical. No concurrent-position cap or gross / net exposure ceiling.
- High. No Value at Risk or Conditional VaR.
- High. No Monte Carlo bootstrap or historical-crash replay.
- Medium. No automated regime-aware risk scaling beyond the volatility flag.

### 3.4 Portfolio Management and Compliance Layer (Pocket)

| Capability | Function or block | Line |
| --- | --- | --- |
| Account balance (input) | `ACCOUNT_BALANCE = 10000` | 48 |
| Sidebar capital and risk inputs | (Streamlit block) | 3612 to 3617 |
| Symbol pinning | `SYMBOL = "GOLDm#"` | 38 |
| Trading session awareness | `calc_session_status` | 3678 |
| Skip-on-closed-market | (inline) | 2932 |
| PnL and trade-journal panel | (Streamlit block) | 5253 to 5356 |
| Per-direction stats (BUY / SELL / WAIT) | `calc_full_trade_stats` | 3254 to 3295 |

Portfolio gaps:

- Critical. Single symbol, single strategy. No multi-strategy capital allocator.
- High. No on / off toggle or weight per strategy.
- Medium. No trading-hour or jurisdictional compliance rules beyond the news filter.
- Medium. No instrument whitelist or blacklist.

### 3.5 Six-Phase Workflow — Current State

| Phase | State | Evidence in code |
| --- | --- | --- |
| 1. Idea Generation and Data Prep | Active | MT5 ingestion lines 73 to 124; 2000 H4 bars cached at 3642 to 3645. |
| 2. Alpha Research and Backtesting | Absent | Only post-trade stats on live log. No harness against historical data. |
| 3. Risk Assessment and Stress Testing | Absent | No Monte Carlo, no crash replay. |
| 4. Paper / Forward Testing | Absent | `execute_trade` always routes to live MT5. No demo or sandbox toggle. |
| 5. Production and Capital Allocation | Active | `execute_trade` line 3030; UI fire button line 2669. |
| 6. Monitoring and Rebalancing | Active | Trade-log writes 3027 to 3029; position panel 5235 to 5250; `volume_monitor_log.json` (latest entry timestamped 2026-04-02). |

---

## 4. Target Package Layout

```
D:\Xtrade
  xtrade
    __init__.py
    quant                  Team I  Chrit
      indicators.py        calc_pivot, calc_atr_wilder, calc_stochastic, calc_ma_system, calc_vwap
      smc.py               find_structure_swings, find_impulse_move, detect_trend, detect_market_structure
      ict.py               ict_detect_fvg, ict_detect_ob, ict_detect_liquidity_levels, ict_find_confluence
      probability.py       find_cz, calc_level_probs, calc_step_probs, calc_matrix_probs
      volume.py            calc_volume_all, analyze_volume_v2
      signals.py           score_signal, generate_hint, calc_anti_chase
      decision.py          ai_decision_engine
      backtest.py          NEW  closes Phase 2 gap
    engineering            Team II  Dante
      mt5_client.py        ensure_mt5, get_ohlcv, multi-tf fetchers, get_tf_data
      execution.py         execute_trade, get_positions, close_pos, get_mt5_deal_history
      persistence.py       load_log, save_trade_log
      cache.py             NEW  shared OHLCV cache
    risk                   Team III  Vix
      sizing.py            lot_size_calc, RISK_PERCENT
      stops.py             ATR / harmonic SL and TP placement
      metrics.py           calc_full_trade_stats
      news_filter.py       check_news_filter
      regime.py            volatility-regime detection
      kill_switch.py       NEW  daily-loss limit, consecutive-loss halt
      exposure.py          NEW  concurrent-position cap, gross / net exposure
      var.py               NEW  historical VaR and CVaR
      monte_carlo.py       NEW  closes Phase 3 gap
    portfolio              Team IV  Pocket
      allocation.py        NEW  multi-strategy allocator
      session.py           calc_session_status
      reporting.py         PnL panel, equity curve, trade journal
      compliance.py        NEW  trading-hour rules, instrument whitelist
    workflow
      paper_trading.py     NEW  closes Phase 4 gap
      monitor.py           volume_monitor_log writer and health checks
      kill_switch_loop.py  NEW  background daemon polling risk.kill_switch
    app.py                 Streamlit dashboard entry point
  tests
    quant, engineering, risk, portfolio
  legacy
    gold_ai_pro_v4_1_v26.py
    snapshots               (1) through (25) historical backups
  volume_monitor_log.json
  winter_trade_log.json
  ORG_FRAMEWORK.md
```

The MT5 SDK becomes the property of `engineering/mt5_client.py` exclusively. The kill switch becomes a precondition of every `execute_trade` call. The allocator becomes the only path from a signal to an order.

---

## 5. Roster and Evaluation Cycles

| Owner | Team | Daily | Weekly | Monthly |
| --- | --- | --- | --- | --- |
| Chrit | Quant | Review prior session's signals against outcomes. | Recalibrate models against slippage report from Dante. | Deep post-trade analysis. Decide which alphas to retire. |
| Dante | Engineering | Monitor server and broker connectivity health. Watch latency dashboards. | Report real-world slippage and execution-quality stats to Chrit. | Capacity review. Infra cost vs. throughput. |
| Vix | Risk | Calculate Daily VaR. Confirm kill-switch state is green. | Review risk-limit breaches and near-misses. | Report on macro market regime. Update stress-test scenarios. |
| Pocket | Portfolio | Log Daily PnL and reconcile against broker. | Cross-functional meeting to break silos. Approve any risk-limit changes. | Portfolio rebalance based on alpha decay. Approve next-cycle capital allocation. |

Weekly cross-functional meetings are mandatory. Operational silos are listed as a known blind spot of this organizational model.

---

## 6. Gaps Register

Severity scale: Critical (blocks safe production), High (blocks scale), Medium (limits maturity), Low (nice-to-have).

| Gap | Severity | Owner | Target module |
| --- | --- | --- | --- |
| Kill switch and daily-loss limit | Critical | Vix | `risk/kill_switch.py` |
| Concurrent-position cap and exposure ceiling | Critical | Vix | `risk/exposure.py` |
| Multi-strategy capital allocator | Critical | Pocket | `portfolio/allocation.py` |
| Paper-trading sandbox | High | Pocket and Dante | `workflow/paper_trading.py` |
| Backtest harness over historical OHLCV | High | Chrit | `quant/backtest.py` |
| Monte Carlo bootstrap and crash replays | High | Vix | `risk/monte_carlo.py` |
| Historical VaR and CVaR | High | Vix | `risk/var.py` |
| Background kill-switch daemon | High | Vix and Dante | `workflow/kill_switch_loop.py` |
| Async / streaming market data | Medium | Dante | `engineering/cache.py` (and follow-on) |
| Trading-hour and jurisdictional compliance rules | Medium | Pocket | `portfolio/compliance.py` |
| ML alpha layer | Low | Chrit | future `quant/ml/` |
| Tick-data capture | Low | Dante | future `engineering/tick_store.py` |

---

## 7. Strengths and Blind Spots Inherited from the Framework

Strengths preserved by this layout:

- Emotionless execution. The entire signal-to-order path is code-driven.
- Scalability and computational speed. Quant modules are pure-function and parallelizable.
- Institutionalized knowledge. Tacit trading expertise is codified into Python.
- Quantifiable risk. MaxDD, Sharpe, Profit Factor, expectancy are explicit metrics in `risk/metrics.py`.

Blind spots this layout must defend against:

- Over-fitting and curve-fitting. The backtest harness must support walk-forward and out-of-sample windows from day one.
- Infrastructure execution risk. The single MT5 importer rule and the background kill-switch daemon are the controls.
- Black-swan events. Crash replays in `risk/monte_carlo.py` and the manual kill-switch override are the controls.
- Operational silo effect. Mandatory weekly cross-functional meeting in section 5 is the control.

---

## 8. Glossary

| Term | Meaning |
| --- | --- |
| ATR | Average True Range, a volatility measure. Wilder's smoothing is used. |
| BOS | Break of Structure, a directional swing-high or swing-low break. |
| CHoCH | Change of Character, a swing failure that signals trend reversal. |
| CVaR | Conditional Value at Risk, the expected loss beyond the VaR threshold. Also called Expected Shortfall. |
| Expectancy | Win-rate-weighted average profit per trade. Computed as wr times avg_win minus lr times avg_loss. |
| FVG | Fair Value Gap, an imbalance between three consecutive candles where the first and third do not overlap. |
| ICT | Inner Circle Trader, a body of price-action concepts including FVG, OB, liquidity, and structure. |
| MaxDD | Maximum Drawdown, the worst peak-to-trough equity decline. |
| MFI | Money Flow Index, a volume-weighted RSI variant. |
| OB | Order Block, the last opposing candle before an impulsive move. |
| OBV | On Balance Volume, cumulative signed volume. |
| PF | Profit Factor, gross wins divided by gross losses. |
| Sharpe | Risk-adjusted return. Mean excess return divided by standard deviation of returns. |
| SMC | Smart Money Concepts. A framework based on institutional order flow and liquidity. |
| VaR | Value at Risk. The loss threshold not expected to be exceeded at a given confidence over a horizon. |
| VWAP | Volume Weighted Average Price. |
| WR | Win Rate, the share of trades closed profitably. |

---

## 9. How to Use This Document in NotebookLM

1. Open NotebookLM at notebooklm.google.com and create a notebook named "Xtrade Org Framework".
2. Click Add source then Upload, and select `D:\Xtrade\ORG_FRAMEWORK.md`.
3. Optional. Also upload `D:\Xtrade\legacy\gold_ai_pro_v4_1_v26.py` so the notebook can ground code-level answers in the canonical file.
4. Suggested ingestion-verification prompt: "Which module owns the kill switch and what gap does it close?" The expected answer cites `risk/kill_switch.py` and the daily-loss-limit gap from section 6.
5. Other useful prompts:
   - "List every gap and its target module."
   - "Which functions belong to the Quant team and where do they live in the current monolith?"
   - "What is the difference between Phase 4 and Phase 5 of the workflow in this codebase today?"
