# Xtrade golden-value test suite

Pins the numeric output of each Quant function against a known-good baseline.
If a refactor changes the math (intentionally or by accident), the affected
test fails loudly.

## Layout

```
tests/
├── _helpers.py             Fixture loaders + tolerant compare + TestRunner
├── run_all.py              Discovers and runs every test_*.py
├── fixtures/
│   ├── _generate.py        One-shot generator: snapshots OHLCV + outputs
│   ├── ohlcv_h4.json       Raw OHLCV snapshots from MT5
│   ├── ohlcv_d.json
│   ├── ohlcv_w.json
│   ├── ohlcv_m.json
│   ├── expected_indicators.json    Golden outputs per module
│   ├── expected_probability.json
│   ├── expected_smc.json
│   ├── expected_signals.json
│   └── expected_decision.json
└── quant/
    ├── test_indicators.py     calc_pivot, calc_mr_ms, calc_adr, calc_atr,
    │                          calc_reach, calc_stochastic, calc_vwap,
    │                          calc_vr, calc_rw   (10 cases)
    ├── test_probability.py    calc_prob_hl, calc_level_probs,
    │                          calc_step_probs, find_cz  (4 cases)
    ├── test_smc.py            find_structure_swings, find_impulse_move,
    │                          calc_fib_zones, detect_market_structure,
    │                          detect_trend  (5 cases)
    ├── test_signals.py        score_signal, generate_hint, get_context,
    │                          calc_anti_chase  (4 cases)
    └── test_decision.py       ai_decision_engine on synthetic input
                                (1 case, deterministic without market data)
```

**Current coverage: 24 cases across the 5 most-load-bearing modules.**

## Running

```powershell
python -m tests.run_all                  # everything
python -m tests.quant.test_indicators    # one module
```

Each `test_*.py` is a standalone script — run it directly with `python …` to
see its output. `run_all.py` orchestrates them and reports a combined exit
code (0 = all pass, 1 = anything failed).

## How fixtures work

1. `_generate.py` connects to MT5 and pulls H4/D/W/M OHLCV for the configured
   symbol (default `GOLDm#`).
2. It calls each target Quant function on the snapshot.
3. It serializes the outputs to `expected_*.json`.
4. Tests load the same OHLCV from disk, call the functions, and compare
   against the saved outputs with a tolerant numeric comparison
   (`abs_tol=0.01`, `rel_tol=1e-6`).

## When tests fail

**Case A — refactor changed math unintentionally.**
The failure output prints the exact mismatched key path and values, e.g.
`calc_pivot.R1: numeric mismatch got=4523.45, expected=4523.40, diff=0.05`.
Fix the code; the test will pass again.

**Case B — change was intentional** (e.g. you adopted a different ATR
formula, or upgraded `score_signal`'s weighting).
Regenerate the baseline:

```powershell
python -m tests.fixtures._generate
```

This rewrites every `expected_*.json`. **The OHLCV snapshots are also
refreshed** — this is intentional, so the new baseline always reflects
current broker data. If you want to preserve the original OHLCV (so
historical tests stay stable), copy `ohlcv_*.json` aside before
regenerating.

## Determinism notes

- All tests are deterministic given the fixtures: same inputs → same outputs.
- `ai_decision_engine` uses a synthetic frozen input set baked into both
  `_generate.py` and `test_decision.py` so it's broker-independent. If you
  change either file, change the other to match.
- Clock-dependent functions (`check_news_filter`, `calc_session_status`,
  `calc_time_status`) are now fully covered — each takes an optional
  `_now_utc` test seam, so `tests/risk/test_news_filter.py` and
  `tests/portfolio/test_session.py` pin every branch with explicit UTC
  datetimes (no `freezegun` dependency needed).
- Tests still skip broker-dependent functions (`mtf_trend`,
  `td_multi_tf`) — they require a live MT5 connection, not just a clock.

## Adding new tests

1. Add the function's expected output to the relevant
   `compute_expected_*` function in `_generate.py`.
2. Re-run the generator: `python -m tests.fixtures._generate`.
3. Add a `r.case(...)` line to the matching test file.
4. Re-run `python -m tests.run_all`.

The `close_enough` helper in `_helpers.py` recursively walks dicts and
lists, so most return types work without custom comparison code.
