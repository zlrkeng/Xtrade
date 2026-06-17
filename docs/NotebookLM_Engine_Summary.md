# MULTISCREEN / GOLD AI PRO Trading Engine — Consolidated Summary for NotebookLM

Document purpose: a single, self-contained knowledge source describing (1) the system's history and architecture, (2) the "10× bug" — a contract-specification error that inflated simulated drawdown tenfold, and (3) the corrected system rules and performance baseline. It is written as standalone prose so a language model can answer questions about it without external references.

Last updated: 2026-06-17. Authoritative against code in `C:\Xtrade` (engine, commit `2a83da6`) and `C:\MULTISCREEN` (dashboard, commits `6f90c00` and `db9398c` on branch `master`).

---

## 0. Glossary (read this first)

- **GOLD AI PRO**: the live trading-execution application. A Streamlit app at `C:\Xtrade`, served on port 8501. It is the only component that places real orders, and it owns the Kill Switch, FORCE FLAT, Risk Limits, and Compliance controls.
- **MULTISCREEN**: a read-only "copilot" dashboard. A Flask app at `C:\MULTISCREEN`, served on port 5000. It mirrors GOLD AI PRO's analytics for research and charting but never trades (it attaches to MetaTrader 5 in read-only mode).
- **MetaTrader 5 (MT5)**: the broker trading terminal/API that supplies live prices and executes orders. The broker is XM Global.
- **`GOLDm#`**: the broker's *mini* gold symbol — the gold instrument actually quoted and traded on this MT5 feed. It is **1 ounce per lot**. There is no plain `XAUUSD` or `GOLD` symbol on this terminal; only `GOLDm#`.
- **`XAUUSD` (standard gold)**: the *conventional* gold contract of **100 ounces per lot**. It is a different instrument from `GOLDm#` and is NOT what trades on this feed. Confusing the two is the root of the bug below.
- **Contract size**: how many units (ounces, for gold) one "lot" represents. Profit/loss scales directly with it.
- **Minimum lot (`volume_min`)**: the smallest position the broker allows. Below the capital needed to risk 1% within one minimum lot, every trade is forced to risk more than 1%.
- **Drawdown (DD)**: the peak-to-trough equity decline. "Max DD" is the worst such decline over the test window. The system's mandated risk limit (KPI) is a maximum drawdown of 35%.
- **Backtest / SimulatedBroker**: the offline simulation used to measure a strategy. It computes position size and profit/loss from configured constants — which is exactly why a wrong constant corrupts its output.
- **Paper trading**: a live-but-fake-money mode that also used the simulated constants.
- **Upgraded vs. baseline strategy**: "baseline" is the raw pivot mean-reversion rule; "upgraded" adds the filter stack (regime, news, higher-timeframe confluence, etc.).

---

## 1. System History and Architecture

### 1.1 Two cooperating applications
The project is two applications that share a quantitative engine but have opposite jobs:

1. **GOLD AI PRO (`C:\Xtrade`, Streamlit, port 8501)** — the live-execution app. It trades real money and holds all the risk-control surfaces (Kill Switch, FORCE FLAT, Risk Limits, Compliance).
2. **MULTISCREEN (`C:\MULTISCREEN`, Flask, port 5000)** — a read-only multi-pane charting and research dashboard. It mirrors GOLD AI PRO's analytics so the trader can study levels, probabilities, and backtests, but it is launched in attach-read-only mode and never places an order.

Critically, **the two applications do not share one engine at runtime.** MULTISCREEN does not import the code in `C:\Xtrade`. Instead it vendors its own, git-tracked, and by-now *diverged* copy of the engine at `C:\MULTISCREEN\xtrade\`. This single fact explains why the bug fix described below had to be implemented twice, once in each repository.

### 1.2 The analytical core
Every session the engine computes 13 floor-trader pivot levels (the central pivot P, resistances R1–R3, supports S1–S3, and mid-levels) from the prior period's high/low/close. Each level carries two side-by-side touch-probability estimates:
- **ATLAS** — a static, frequentist touch-count baseline, pinned by a golden-value test suite.
- **Matrix** — an adaptive estimate: exponentially weighted, using a Wilson confidence-interval lower bound, with memory length scaled to the live volatility regime (LOW / NORMAL / HIGH / EXTREME).

On top of this sits a research-and-execution surface: a signal-intelligence scorecard, higher-timeframe confluence filtering, news-blackout suppression, position-sizing, value-at-risk / CVaR / Sharpe metrics, walk-forward in-sample/out-of-sample backtesting, Monte Carlo equity fans, regime-gated selection, paper trading, crash replay, and cross-symbol correlation. Data comes from three live sources — MetaTrader 5 (foreign exchange, gold, indices), Hyperliquid (crypto), and yfinance (Indian equities) — all buffered in a persistent SQLite store.

### 1.3 The symbol-metadata registry (`symbols.py`) — the keystone
The most important architectural change of this era is a new module, `xtrade/symbols.py`, that is the **single source of truth for every per-symbol property.** Previously, asset-class assumptions were duplicated and inconsistent across several files (level sizing, paper-trade price formatting, the backtest cost model, and risk sizing). That duplication had already caused two bugs: it misclassified gold as a foreign-exchange pair, and it mishandled Japanese-yen pairs (a yen "pip" is 0.01 and the quote currency is JPY, which had overstated USDJPY profit/loss roughly 150-fold).

The registry uses one classifier — `asset_class()` returning `metal | rate | fx | fx_jpy | index | crypto` — from which everything else derives:
- **Contract size:** silver = 5000, `GOLDm#` = **1.0**, standard `XAUUSD`/`GOLD` = 100, foreign exchange = 100,000, index/crypto = 1.0.
- **Minimum lot:** `GOLDm#` = **0.1**, everything else = 0.01.
- **USD profit/loss factor:** USD-quoted symbols = 1.0; JPY-quoted symbols = 1/price (this is the fix for the 150× USDJPY error).

The rule the registry enforces: **never hardcode a contract size again, and never conflate `GOLDm#` (1 oz/lot) with standard gold (100 oz/lot).**

---

## 2. The "10× Bug" — Full Context

### 2.1 What the bug was
For a long time the engine assumed a single gold contract convention: **contract size 100 (100 ounces per lot) and minimum lot 0.01.** That convention is correct for *standard* `XAUUSD`. It is **wrong for `GOLDm#`**, which is the gold symbol the broker actually quotes and trades, and which is really **1 ounce per lot with a minimum lot of 0.1.**

### 2.2 Why it produced a tenfold error
In the simulated backtester, both the smallest tradeable position and its profit/loss are computed from those two constants. With the wrong convention the smallest position was modeled as:

- **Modeled (wrong):** 0.01 lot × 100 oz × \$1/oz move = **\$1.00 per \$1/oz move.**

With the broker-verified convention it should be:

- **Real (correct):** 0.1 lot × 1.0 oz × \$1/oz move = **\$0.10 per \$1/oz move.**

The modeled minimum position was therefore **exactly ten times more dollar-sensitive than reality.** Every drawdown figure computed on a minimum-lot account in simulation was inflated by exactly 10×.

### 2.3 What the inflated numbers wrongly "proved"
Because small accounts trade at the minimum lot, the 10× inflation fell entirely on them. This produced a thesis — now retracted — that the strategy required a capital floor of about **\$371** and that micro accounts of \$100 to \$300 were non-viable, supposedly facing 12–31% single-trade swings. That conclusion was an artifact of the wrong contract specification, not a property of the strategy.

### 2.4 What was NOT affected — the live money was always sized correctly
This is the most important caveat. The bug lived in the *measurement and research layer*, not in live execution:

- The live order path (`execution.py`) clamps order volume to the **real** minimum lot (0.1) that it reads from MetaTrader 5 at runtime, and MetaTrader 5 computes the real fill profit/loss at the real contract size. So live position sizing and live profit/loss were always correct.
- The live drawdown-protection circuit sums the real MT5 position profit, so it too was always correct.

Only two components inherited the 10× error:
1. The **simulated backtester** (the `SimulatedBroker`, configured with contract 100 and minimum lot 0.01) — which is exactly the component that generated the published thesis.
2. **Paper-trading mode**, whose default contract size was also 100, making paper profit/loss 100× off in absolute terms.

In one sentence: **the bug corrupted the story the team told about the strategy, never the money the strategy actually risked.**

### 2.5 How it was found and confirmed
A live MetaTrader 5 probe on 2026-06-16 (XM Global, USD account, symbol `GOLDm#`) read the broker's actual contract specification directly:
- `trade_contract_size = 1.0` (1 lot = 1 ounce)
- `volume_min = 0.1` (smallest position)
- `volume_step = 0.01`, `volume_max = 100`
- `point` = `tick_size` = `tick_value` = 0.01, `digits` = 2
- Live spread ≈ 32 points = about \$0.32 per ounce.

This confirmed that the simulated minimum position should be \$0.10 per \$1/oz move, not \$1.00 — proving the 10× overstatement.

### 2.6 The two fixes
Because the live app and the dashboard keep separate engine copies, the correction was applied twice:

**Engine — `C:\Xtrade`, commit `2a83da6`:**
- `config.py`: contract size 100 → **1.0**; broker minimum lot 0.01 → **0.1**.
- `config.py`: the empirical worst-case drawdown constant 130 → **15**, which moves the computed capital floor from \$371 to about **\$43** (see Section 3).
- Sizing and backtest code parametrized so both position sizing and simulated profit/loss use the real constants.
- Paper-trading default contract size 100 → 1.0; exposure/notional cap 100 → 1.0; the automated-signal gate changed from "reject below 0.01 lot" to "reject below the broker minimum lot."
- The capital-floor validator now successfully constructs a \$100 account instead of rejecting it. The full test suite passes (28 test files).

**Dashboard — `C:\MULTISCREEN`, commits `6f90c00` and `db9398c` (merged into `master`):**
- Routed every sizing path through the new `xtrade/symbols.py` registry (the engine repo does not yet have this module).
- The position-sizing API panel, paper/replay/backtest, and the automated-signal pipeline all now derive contract size and minimum lot from the registry rather than from hardcoded constants.
- The JavaScript front end is a thin client with no hardcoded \$371 or \$107 values. The full test suite passes (49 tests).

**Deliberately left for later:** one module, `portfolio/allocation.py`, still carries a 0.01 minimum lot, but it is never constructed in any live path; changing it has multi-strategy weighting side effects that need their own design pass. Two documents still cite the old numbers cosmetically (`DEVELOPER_PROPOSALS_AND_ROADMAP.md` and a README notional line); they are not wired into behavior.

---

## 3. The New Performance Baseline

Test configuration: the canonical backtest engine driven over **five years of 4-hour (H4) bars** (~7,850 bars), using the **upgraded** strategy at **1% risk**, on **`GOLDm#`** under the broker-verified 1.0 / 0.1 specification.

### 3.1 Before-and-after headline numbers

| Metric | Old (wrong 100 / 0.01) | Corrected (1.0 / 0.1) |
|---|---|---|
| Worst-case Max Drawdown, upgraded strategy | \$107.34 | \$10.73 (exactly 10× smaller) |
| Worst-case Max Drawdown, baseline mode | \$377.15 | about \$37.72 (10× scaling; inferred, not re-measured) |
| Empirical worst-case drawdown constant | 130 | 15 |
| Capital floor (minimum viable balance) | \$371 | about \$43 (computed as \$15 ÷ 0.35) |
| Real implied capital floor | — | about \$31 |
| \$100–\$300 accounts | rejected by the validator | accepted and viable on drawdown |

The capital floor is computed as the empirical worst-case dollar drawdown divided by the 35% maximum-drawdown KPI: \$15 ÷ 0.35 ≈ \$43.

### 3.2 Per-account-tier maximum drawdown (corrected, upgraded, 5-year)
Under the corrected specification, every account tier from \$100 to \$1000 holds the 35% drawdown KPI:

| Starting balance | Maximum drawdown | Passes 35% KPI |
|---|---|---|
| \$100 | 10.7% | Yes |
| \$200 | 7.2% | Yes |
| \$300 | 5.4% | Yes |
| \$500 | 2.1% | Yes |
| \$750 | 1.5% | Yes |
| \$1000 | 1.1% | Yes |

Under the old (wrong) specification, the absolute drawdown was identical across all tiers because sizing was clamped at the 0.01 minimum lot — so only \$500-and-up accounts passed, and \$100/\$150/\$200/\$300 accounts were flagged as ruin or breach. That uniform-drawdown pattern was itself a symptom of the wrong contract specification.

### 3.3 Three honesty caveats the fix does NOT remove
1. **Below about \$270, risk per trade still exceeds 1%.** The 0.1-lot broker minimum means a \$100 account is always at minimum lot, which is roughly 2.7% risk per trade. This is survivable, not ruinous — but it is not true 1% risk, and it should be disclosed. The honest fix for very small accounts is more capital, not more filters.
2. **The fix does not manufacture a trading edge.** The strict institutional baseline still rests on a thin gold sample (about 7 trades, with a win-rate confidence interval roughly 42%–99%). This correction fixes the capital-floor and drawdown arithmetic; it does not make the edge statistically proven. The edge remains a hypothesis pending a larger sample.
3. **The fix is specific to `GOLDm#`.** Standard `XAUUSD` (100 ounces per lot) keeps the higher capital floor. The roughly-\$43 floor must not be applied to standard gold.

### 3.4 Forward strategy findings (for context)
- The regime filter is the only filter that improves the edge on its own: alone it roughly doubles per-trade expectancy (from about \$12.76 to \$22.90), raises the profit factor from 1.43 to 2.06, and cuts drawdown. It should be the strategy's spine.
- A "lean" configuration (regime filter only) on the 1-hour (H1) timeframe is the breakthrough: it is the only configuration across all tested timeframes that holds the 35% drawdown KPI while keeping both reasonable trade volume and positive return (about 27.6% drawdown, roughly +83% return, about 80 trades over two years). It survives the real \$0.32/oz spread, netting about +78%.
- The drawdown-protection circuit is a capital-preservation backstop, not a drawdown fix. On a minimum-lot account it freezes trading after a losing streak, leaving maximum drawdown unchanged while destroying returns and deadlocking recovery. Modeling it refuted an earlier idea that "regime plus circuit" would beat the filter stack.

---

## 4. The New System Rules (authoritative)

1. **`GOLDm#` has contract size 1.0 (1 ounce per lot) and minimum lot 0.1** — not 100 / 0.01. All position sizing, profit/loss, and drawdown math must derive from the `symbols.py` registry.
2. **The capital floor is about \$43**, down from \$371. Accounts of \$100 to \$300 are viable on the drawdown KPI.
3. **Below about \$270, the 0.1-lot minimum forces more than 1% risk per trade** (a \$100 account is roughly 2.7% per trade). This is survivable but must be disclosed.
4. **Live execution was never mis-sized.** It always clamped to the real broker minimum lot and used the real fill profit/loss. The 10× error existed only in the simulated backtest and paper-trading mode — the measurement layer.
5. **`symbols.py` is the single source of truth.** Contract sizes, minimum lots, price precision, and currency conversion are never hardcoded elsewhere.
6. **`GOLDm#` (1.0 / 0.1) and standard `XAUUSD` (100 / 0.01) are different instruments** with different capital floors and must never be conflated.
7. **The go-forward strategy spine is the regime filter on the 1-hour timeframe (lean mode).** The drawdown circuit is a backstop, not a fix; capitalization is the honest fix for small accounts.

---

## 5. Open Questions and Forward Work

- The corrected baseline-mode drawdown (\$377.15 → about \$37.72) is an arithmetic inference from the 10× scaling, not a fresh measurement; the upgraded figure (\$10.73) was directly measured.
- `portfolio/allocation.py` still carries a 0.01 minimum lot. It is dormant (never constructed live), but a future multi-strategy weighting design must reconcile it.
- Two documents still cite the old \$371 / contract-100 numbers cosmetically and should be updated.
- The trading edge itself is still unproven on a thin sample; longer and finer test windows are required before any claim about live profitability.
- The live engine repository (`C:\Xtrade`) has no git remote configured, so it cannot yet be backed up or pushed off the machine.

---

End of summary. This document is internally consistent and self-contained; all figures trace to the engine configuration (`C:\Xtrade\xtrade\config.py`), the symbol registry (`C:\MULTISCREEN\xtrade\symbols.py`), the commits cited above, and the five-year `GOLDm#` H4 backtest.
