"""Tests for the unified analyze() engine (Phase 3, Thrust 1).

Proves the single-source-of-truth engine:
  1. runs end-to-end on the golden fixtures with no broker;
  2. exposes every field the dashboard unpacks (the delegation contract);
  3. produces internally-consistent core values (entry/sl wiring, price).

Run::

    python -m tests.quant.test_analysis
"""
from __future__ import annotations

import sys

from tests._helpers import TestRunner, load_ohlcv

from xtrade.config import Settings
from xtrade.quant.analysis import analyze, Analysis


# The exact attribute names the dashboard analysis block binds and its ~30
# panels render from. If analyze() ever stops producing one of these, the
# delegation in app.py would raise at render time — so we pin them here.
DASHBOARD_FIELDS = [
    "curr_price", "winter", "d_piv", "mr_ms", "dev_piv", "dev_delta_p", "dev_mr_ms",
    "adr", "adr_pctile", "atr_val", "atr_d1_val", "vr_val", "rw_val", "rw_status",
    "vol_regime", "vol_scale", "vwap_price", "vwap_delta", "vwap_b1u", "vwap_b1d",
    "vwap_b2u", "vwap_b2d", "vwap_zone", "vwap_dir", "vwap_dir_delta", "cz_list",
    "long_stop", "short_stop", "atr_floor", "buf_r2", "buf_s2", "delta_r2",
    "delta_s2", "cl_pct", "used_pct", "live_pct", "probs", "prob_counts",
    "prob_eligible", "prob_total", "step_probs_rolling", "step_probs_touch",
    "p_up", "p_down", "bias", "live_probs", "mx_probs", "mx_counts", "mx_eligible",
    "mx_total", "mx_steps", "mx_step_touch", "mx_up", "mx_down", "mx_bias",
    "trend_dir", "trend_pat", "ms", "mtf_data", "signal", "confidence", "bull_sc",
    "bear_sc", "rsi_v", "reasons", "hint", "hint_detail", "conf_label",
    "context_str", "sess_active", "sess_overlap", "sess_name", "sess_tag",
    "yest_close", "u_step", "d_step", "near_name", "near_dist", "time_status",
    "news_status", "news_msg", "news_event", "chase_on", "adaptive_on",
    "entry_ref", "fib_levels", "fib_swings", "td_h4", "td_mtf", "ma_sys",
    "ict_zones", "vrvp", "market_mode", "sniper_setup", "flow_setup", "stop_hunt",
    "rr_guide", "scenario", "entry_p", "sl_p", "tp1_p", "tp2_p", "tp3_p", "lot",
]


def _run() -> Analysis:
    return analyze(
        df_h4=load_ohlcv("h4"), df_d=load_ohlcv("d"),
        df_w=load_ohlcv("w"), df_m=load_ohlcv("m"),
        settings=Settings(),
    )


def test_runs_on_fixtures(r: TestRunner) -> None:
    try:
        a = _run()
    except Exception as exc:  # noqa: BLE001 — surface the exact failure
        print(f"  analyze() raised: {exc!r}")
        r.case("analyze() runs on fixtures with no broker", condition=False)
        return
    r.case("analyze() runs on fixtures with no broker", condition=isinstance(a, Analysis))


def test_delegation_contract(r: TestRunner) -> None:
    a = _run()
    missing = [f for f in DASHBOARD_FIELDS if not hasattr(a, f)]
    r.case(f"Analysis exposes all {len(DASHBOARD_FIELDS)} dashboard fields",
           condition=not missing)
    if missing:
        print(f"  MISSING: {missing}")


def test_core_consistency(r: TestRunner) -> None:
    a = _run()
    h4 = load_ohlcv("h4")
    r.case("curr_price = round(last H4 close, 2)",
           got=a.curr_price, expected=round(float(h4["close"].iloc[-1]), 2))
    r.case("signal is a valid verdict",
           condition=a.signal in ("BUY", "SELL", "WAIT"))
    r.case("0 <= confidence <= 100", condition=0 <= a.confidence <= 100)
    # Entry/sizing wiring is consistent with the signal.
    if a.signal == "WAIT":
        r.case("WAIT → flat entry & zero lot",
               condition=(a.entry_p == 0 and a.lot == 0))
    else:
        r.case("actionable signal → entry at price, SL set, lot >= 0",
               condition=(a.entry_p == a.curr_price and a.sl_p != 0 and a.lot >= 0))
    # Injected broker-only fields stay None when not supplied.
    r.case("mtf_data/td_mtf/df_m15 default to None (pure run)",
           condition=(a.mtf_data is None and a.td_mtf is None and a.df_m15 is None))


def main() -> int:
    r = TestRunner("analysis")
    test_runs_on_fixtures(r)
    test_delegation_contract(r)
    test_core_consistency(r)
    return r.finish()


if __name__ == "__main__":
    sys.exit(main())
