# XTrade Upgrade Dossier — Sections 1-4 and Backtest Validation

Status: living document. Source format: NotebookLM-ready (plain ATX headings,
plain pipe tables, no HTML, no inline images).

This document consolidates a four-part upgrade to the XTrade gold trading
system plus the mandated multi-account backtest validation. It is written as
a single self-contained source so it can be queried directly in NotebookLM.

Canonical system: XTrade, a high-risk XAU/USD (GOLDm#) trading system built
on MetaTrader 5, organized along a four-team / six-phase proprietary-trading
framework. Primary timeframe H4.

---

## 1. Architectural Rule — ATLAS versus Matrix

XTrade's signal core has two layers that must stay separate.

ATLAS is the price-structural layer. It answers the geometric question "did
price touch this pivot level". In code it is `calc_level_probs` and
`calc_step_probs` in `xtrade/quant/probability.py`. ATLAS logic is frozen:
it must not be modified, and the golden-value test suite pins it.

The Matrix is the statistical layer. It answers "given the touch history,
what is the calibrated probability". The Matrix may be developed and
refactored, on the strict condition that it stays decoupled from ATLAS and
cannot ripple into ATLAS.

Enforcement: the upgraded Matrix lives in a separate module
`xtrade/quant/matrix.py` that does not import the ATLAS functions. The ATLAS
function bodies are hashed with SHA-256 and the hashes are pinned in
`tests/quant/test_matrix.py`; any edit to an ATLAS function flips a hash and
fails the test. The nine frozen ATLAS functions are find_cz, calc_prob_hl,
calc_level_probs, calc_prob_accuracy, calc_step_probs,
calc_step_from_touch_probs, calc_step_count, calc_nearest_pivot, and
calc_live_probs.

---

## 2. Section 1 — Quant Core: Adaptive Matrix

### 2.1 Goal

Replace the Matrix's fixed historical-frequentist probabilities with adaptive
probabilities that respond to structural shifts in XAU/USD, and attach an
explicit confidence interval that penalizes small sample sizes.

### 2.2 EWMA weighting

The Matrix replaces uniform sample weight with an exponentially weighted
moving average. The weight of sample i in a window of N is

    w_i = (1 - alpha) ^ (N - 1 - i)

so the newest bar has weight 1.0 and older bars decay. The smoothing
constant alpha is derived from a half-life and scaled by the volatility
regime:

    alpha_base = ln(2) / half_life_bars        (default half_life = 60 bars)
    alpha      = alpha_base * regime_multiplier

Regime multipliers and resulting memory:

| Regime  | Multiplier | alpha   | Half-life (bars) |
|---------|-----------:|--------:|-----------------:|
| LOW     | 0.5        | 0.00578 | 120              |
| NORMAL  | 1.0        | 0.01155 | 60               |
| HIGH    | 1.5        | 0.01733 | 40               |
| EXTREME | 2.5        | 0.02888 | 24               |

A hotter regime shortens the Matrix's memory so recent structure dominates.

### 2.3 Kish effective sample size

A weighted estimator carries less information than its nominal record count.
The Matrix uses the Kish effective sample size:

    N_eff = (sum of w_i) ^ 2 / (sum of w_i ^ 2)

For uniform weights this collapses to N. For the default alpha over a
250-bar window, N_eff is approximately 154.

### 2.4 Wilson score confidence interval

Each level reports a Wilson score interval at z = 1.96 (95 percent):

    denom  = 1 + z^2 / N_eff
    center = (p_hat + z^2 / (2 * N_eff)) / denom
    half   = z * sqrt(p_hat*(1-p_hat)/N_eff + z^2/(4*N_eff^2)) / denom
    lower  = center - half
    upper  = center + half

The backward-compatible Matrix probability dict now carries the Wilson lower
bound as its integer percentage. This mechanically penalizes small samples:

| p_hat | N_eff | Wilson lower bound reported |
|-------|-------|-----------------------------|
| 0.67  | 50    | 53                          |
| 0.67  | 250   | 61                          |

A 67 percent rate from 50 samples reports a strictly smaller number than 67
percent from 250 samples, by construction, not by heuristic.

### 2.5 Deliverables

New module `xtrade/quant/matrix.py` with MatrixConfig, wilson_score_interval,
EWMA helpers, calc_matrix_probs_full and calc_matrix_steps_full plus
backward-compatible wrappers. The legacy 4-tuple return shape
(probs, counts, eligible, total) is preserved; eligible is now the Kish
N_eff. A surgical fixture updater `tests/fixtures/_update_matrix_only.py`
updates only the Matrix golden values, leaving ATLAS values byte-identical.
Test file `tests/quant/test_matrix.py` adds 36 property tests.

---

## 3. Section 2 — Risk Management Upgrades

### 3.1 Unrealized drawdown circuit breaker

The realized-PnL kill switch only sees closed trades. A single large losing
open position can bleed past the daily cap before any closed-trade gate
fires. The new module `xtrade/risk/dd_circuit.py` monitors floating equity
(account balance plus the sum of unrealized PnL on every open position)
against a persisted peak-equity high-water mark.

Three tiers, all below the 35 percent Max Drawdown KPI:

| Tier    | Default threshold | Action                                   |
|---------|-------------------|------------------------------------------|
| WARN    | 20 percent        | Log and dashboard banner; entries allowed|
| HALT    | 30 percent        | Refuse new entries; keep positions open  |
| FLATTEN | 33 percent        | Force-flatten all; set persistent override|

Peak equity is persisted to `drawdown_state.json` and only grows. The
breaker works in both LIVE mode (MT5 positions) and PAPER mode
(SimulatedBroker open list plus a supplied price).

### 3.2 Capital floor enforcement

The Settings dataclass enforces a hard floor on account_balance. A small
account cannot de-risk because the broker minimum lot (0.01) is a hard
floor, so every small account takes the same absolute drawdown in dollars.

The floor is calibrated empirically from the backtest, not theoretically:

    min_viable_balance = empirical_worst_dd_dollars / kpi_max_dd_fraction
                       = 130 / 0.35
                       = approximately 371 dollars

Validation runs at construction and on every attribute mutation, so the
dashboard pattern of mutating DEFAULTS is also gated. The override
allow_undercapitalized=True exists for paper and admin paths only.

Note: the original Section 2 estimate used a theoretical formula that
produced 143 dollars. The 8000-bar backtest proved the true floor is near
307 dollars; the config was recalibrated to 371 dollars (including a safety
margin). The backtest is the source of truth.

### 3.3 Infrastructure health monitor

New module `xtrade/engineering/health.py` adds three checks that protect
against the system itself going dark: MT5 terminal alive (connection plus
logged-in account), daemon heartbeat (the kill-switch daemon writes a
timestamp file every tick; staleness beyond 120 seconds fails the check),
and clock drift (local time versus MT5 server time, fails beyond 5 seconds).
Health failures halt new entries but do not trip the persistent kill switch,
because they are recoverable.

### 3.4 Deliverables

New modules dd_circuit.py and health.py; the DD circuit and an opt-in health
check are wired into execute_trade and the SimulatedBroker; the kill-switch
daemon writes the heartbeat and runs the DD circuit each tick. Test files
test_dd_circuit.py, test_health.py, and test_config_validation.py.

---

## 4. Section 3 — UI Refactoring and Security

### 4.1 Dashboard authentication

The dashboard binds 0.0.0.0:8501 by default, so anyone on the LAN could
press the FIRE button. New module `xtrade/ui/auth.py` gates the dashboard
behind a shared-secret password verified against a PBKDF2-SHA256 hash stored
in the environment variable XTRADE_DASHBOARD_PASSWORD_HASH. Format:

    pbkdf2_sha256$iterations$salt_hex$hash_hex

Default 200000 iterations, 16 random salt bytes per password, constant-time
comparison. A CLI generates the hash: python -m xtrade.ui.auth setpass.
Rate limiting locks the form for 60 seconds after 5 failed attempts. This is
LAN-level protection, not enterprise SSO; production should add a TLS
reverse proxy.

### 4.2 File permissions and state integrity

New module `xtrade/engineering/secure_io.py` provides secure_write_json: an
atomic temp-file-then-replace write that also applies chmod 0o600 (owner
read/write only on POSIX). Every state writer routes through it: the trade
log, the kill-switch state file, the drawdown state file, and the daemon
heartbeat. A user who can edit those JSON files directly would otherwise
bypass every risk gate.

### 4.3 UI decoupling

The monolithic app.py had inline page setup, CSS, and a long sidebar block.
These were extracted to `xtrade/ui/page.py` (page config and CSS) and
`xtrade/ui/sidebar.py` (a render_sidebar function returning a SidebarState
dataclass). The legacy module-level globals are still populated, so the rest
of app.py did not change.

### 4.4 Deliverables

New modules auth.py, page.py, sidebar.py, secure_io.py; app.py wires in the
auth gate and the extracted modules. Test files test_auth.py, test_page.py,
test_secure_io.py.

---

## 5. Section 4 — Data and Testing Infrastructure

### 5.1 JSON log rotation

New module `xtrade/engineering/log_rotation.py` provides a JSONLogRotator
that mirrors RotatingFileHandler semantics while preserving JSON-array
validity. Trade logs and the volume monitor log are single top-level JSON
arrays, so a line-based rotation handler would corrupt them. Rotation
triggers when the active file exceeds log_max_records (default 5000) or
log_max_bytes (default 5 MB). Backups are numbered base.1.json through
base.3.json. The previous save_trade_log silently truncated to the last 500
records, discarding older history; rotation preserves it, and
load_log_with_history reconstructs the full timeline.

### 5.2 Time-dependent mock tests

The functions check_news_filter, calc_session_status, and calc_time_status
were previously skipped as clock-dependent. Each now takes an optional
_now_utc parameter (a test seam, the same pattern as check_kill_switch).
Test files test_news_filter.py and test_session.py pin every branch with
explicit UTC datetimes: every economic event window, the DANGER and CAUTION
boundaries, every trading session and overlap, and the weekday and weekend
time-status branches. No third-party time-freeze library is required.

### 5.3 Deliverables

New module log_rotation.py; save_trade_log routes through it; test files
test_log_rotation.py, test_news_filter.py, test_session.py.

---

## 6. Test Summary

After all four sections the suite has 25 test files and all pass. The new
suites added by this upgrade:

| Suite             | Cases | Section |
|-------------------|------:|---------|
| matrix            | 36    | 1       |
| config_validation | 22    | 2       |
| dd_circuit        | 19    | 2       |
| health            | 23    | 2       |
| secure_io         | 15    | 3       |
| auth              | 35    | 3       |
| page              | 15    | 3       |
| log_rotation      | 28    | 4       |
| news_filter       | 24    | 4       |
| session           | 29    | 4       |

The original 59 golden-value Quant cases remain green. The ATLAS
golden-values are byte-identical to their pre-upgrade baseline.

---

## 7. Backtest Validation — Mandatory KPI

### 7.1 Conditions

Instrument GOLDm#, timeframe H4, window 8000 H4 bars (approximately 5.1
years). Six starting-capital scenarios were tested: 100, 150, 200, 500, 700,
and 1000 dollars. Each was run twice: Baseline (raw ATLAS and Matrix signal,
no entry or risk filters) and Upgraded (all seven filters on: dynamic regime
confidence, volume-divergence veto, structure-based trailing stop,
higher-timeframe confluence, asymmetric drawdown-adjusted sizing, partial
take-profit, and kill-zone session filter).

Mandated KPI: Max Drawdown must not exceed 35 percent across all six account
sizes.

### 7.2 Results — Baseline versus Upgraded

| Account | Max DD Base | Max DD Upgraded | Return Base | Return Upgraded | Profit Factor Base | Profit Factor Upgraded | KPI    |
|---------|------------:|----------------:|------------:|----------------:|-------------------:|-----------------------:|--------|
| 100     | 377.1%      | 107.3%          | +739.9%     | +68.3%          | 1.43               | 2.85                   | FAIL   |
| 150     | 251.4%      | 71.6%           | +493.2%     | +45.6%          | 1.43               | 2.85                   | FAIL   |
| 200     | 188.6%      | 53.7%           | +369.9%     | +34.2%          | 1.43               | 2.85                   | FAIL   |
| 500     | 75.4%       | 21.5%           | +148.0%     | +13.7%          | 1.43               | 2.85                   | PASS   |
| 700     | 53.9%       | 15.3%           | +105.7%     | +9.8%           | 1.43               | 2.85                   | PASS   |
| 1000    | 37.7%       | 10.7%           | +74.0%      | +6.8%           | 1.43               | 2.85                   | PASS   |

Trade count was identical across all accounts: 58 trades Baseline, 13
Upgraded (the filters reject roughly 78 percent of marginal setups). Win
rate improved from 41.4 percent Baseline to 76.9 percent Upgraded.

### 7.3 KPI verdict

Three of six accounts pass. The mandated "35 percent or less across all six"
target is not met, and cannot be met, for a structural reason described
below.

### 7.4 Root cause

The Upgraded strategy's net PnL (298.08 dollars) and Max Drawdown (107.34
dollars) are identical in dollars across all six accounts. The reason: the
position sizer floors every position at the broker minimum lot, 0.01. A
risk-based lot for any account from 100 to roughly 1500 dollars computes
below 0.01 and is clamped up. Every account therefore trades identical
positions and takes identical absolute drawdown.

Max Drawdown percent is therefore 107.34 divided by the balance. The 35
percent KPI line is crossed at 107.34 / 0.35, which is approximately 307
dollars. This is a capital-adequacy constraint, not a strategy flaw.

The Baseline drawdown percentages above 100 percent (for example 100 dollars
showing 377 percent) occur because the backtest measures peak-to-trough on
the cumulative-PnL curve and does not model a broker margin-call stop-out. A
377 percent drawdown means a 100-dollar account would have been wiped out
roughly four times over.

### 7.5 Tighter-stops mitigation

A tighter-stops configuration (stop-loss 0.8 times ATR instead of 1.5,
risk 0.5 percent) was tested on the three failing accounts:

| Account | Max DD | Max DD dollars | Return  | Profit Factor | KPI            |
|---------|-------:|---------------:|--------:|--------------:|----------------|
| 100     | 57.2%  | 57.25          | -27.8%  | 1.48          | FAIL           |
| 150     | 38.2%  | 57.25          | -18.5%  | 1.48          | FAIL           |
| 200     | 28.6%  | 57.25          | -13.9%  | 1.48          | PASS, DD only  |

Tighter stops cut the worst-case dollar drawdown from 107 to 57 dollars,
enough to bring the 200-dollar account under 35 percent. But the
tighter-stops configuration is unprofitable over this window (negative
returns, profit factor 1.48 versus 2.85). The 200-dollar account can satisfy
the drawdown KPI only by crippling the strategy into a loss. It is not a
genuine pass. Conclusion: 100, 150, and 200 dollars are not viable account
sizes.

### 7.6 On the reward-to-risk metric

Raw average-win divided by average-loss fell from 2.03 Baseline to 0.85
Upgraded. This is by design. The trailing stop and partial take-profit
convert the system to a high-win-rate profile (41.4 percent to 76.9
percent); wins are booked earlier and smaller. The genuine risk-adjusted
improvement appears in the metrics that matter: profit factor improved 99
percent (1.43 to 2.85), absolute Max Drawdown fell 72 percent (377 to 107
dollars), and expectancy improved 80 percent (12.76 to 22.93 dollars per
trade).

---

## 8. Recommendations

1. Minimum viable live account size is 500 dollars. It backtests at +13.7
   percent return and 21.5 percent Max Drawdown: KPI-compliant and
   profitable with margin.

2. Account sizes of 100, 150, and 200 dollars are structurally non-viable.
   The capital-floor validator blocks them on a live account; the
   allow_undercapitalized override exists for paper testing only.

3. The mandated KPI as written ("35 percent or less across all six account
   sizes") is physically impossible under a 0.01 broker minimum lot. At or
   above the 371-dollar capital floor the KPI passes with wide margin (21.5
   percent or less). The recommended restatement is "35 percent or less for
   every adequately capitalized account, meaning 500 dollars or more".

4. The unrealized-drawdown circuit breaker remains the live-trading
   backstop. It force-flattens every position at 33 percent floating
   drawdown on any account size, regardless of what the strategy would
   otherwise do.

---

## 9. Deliverable Artifacts

| Artifact                                 | Purpose                              |
|------------------------------------------|--------------------------------------|
| deliverables/BACKTEST_REPORT.md          | Full 6-account backtest report       |
| deliverables/backtest_results.json       | Machine-readable backtest stats      |
| deliverables/XTRADE_UPGRADE_DOSSIER.md   | This document                        |
| xtrade/quant/matrix.py                   | Section 1 adaptive Matrix            |
| xtrade/risk/dd_circuit.py                | Section 2 drawdown circuit breaker   |
| xtrade/engineering/health.py             | Section 2 infrastructure health      |
| xtrade/ui/auth.py                        | Section 3 dashboard authentication   |
| xtrade/engineering/secure_io.py          | Section 3 secure file I/O            |
| xtrade/engineering/log_rotation.py       | Section 4 JSON log rotation          |

End of dossier.
