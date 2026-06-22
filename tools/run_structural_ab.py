#!/usr/bin/env python
"""Committed, reproducible structural-SL A/B validation harness (P3.6).

WHY THIS EXISTS
    The original P3.6 go-live numbers (+26% net, PF 1.75->1.98, CVaR-95 -76%,
    "17 fires") came from an ephemeral prior-session script that no longer
    exists -- nothing in the repo could reproduce them (grep finds zero callers
    of ``backtest(use_structural_sl=...)``). An institutional edge cannot rest
    on an un-reproducible script. This harness pins an EXPLICIT, DOCUMENTED,
    DETERMINISTIC config so any operator -- or any future session -- runs it and
    gets the exact same baseline, and is told immediately if results drift.

DETERMINISM (by construction)
    * FIXED ``date_range`` (NOT "now") -> the same historical OHLCV every run.
      Historical bars are immutable; bumping DATE_TO is a deliberate act that
      requires re-baselining (--update-baseline).
    * RISK-BASED sizing: both account_balance AND risk_percent are pinned. This
      is REQUIRED -- GOLDm# broker_min_lot is 0.1, so the backtest's fallback
      fixed lot (0.05) is silently dropped at the sub-min-lot gate and you get
      ZERO trades. (That bug produced a degenerate "0 trades / 163 computes"
      run during the gap investigation.) Passing risk_percent routes sizing
      through risk.sizing.lot_size_calc (backtest.py:552), which clamps up to
      min_lot.
    * GOLDm# needs copy_rates_range (copy_rates_from_pos returns empty) -> we
      always pass date_range.
    * The base walk-forward has no RNG. Empirically confirmed: the full7 arm
      reproduced bit-identically ($78.33 / PF 3.52 / DD 1.1%) across two
      independent process runs.

ARMS (each run twice: structural SL OFF then ON)
    lean  -- raw signal: all 7 entry/management filters OFF (min_conf + the SMC
             trap-veto only). Isolates the structural overlay on the unfiltered
             signal.
    full7 -- live-representative: all 7 filters ON (regime, volume, HTF, kill
             zone, asymmetric sizing, partial TP, trailing stop) -- the filter
             stack the live engine actually applies. This is the arm that
             answers "does the structural edge generalize to the live config?".

USAGE (run from the engine root, e.g. C:\\Xtrade)
    python tools/run_structural_ab.py                  # run + verify vs committed baseline
    python tools/run_structural_ab.py --update-baseline   # (re)write the committed baseline JSON
    python tools/run_structural_ab.py --json           # also emit machine-readable JSON

EXIT CODES
    0  results match the committed baseline (or baseline just written / absent)
    1  results DIVERGED from the committed baseline (data/code/env changed)
    2  the pinned config (manifest) changed vs the committed baseline -> re-baseline

This is READ-ONLY w.r.t. the live system: it only runs the simulation backtest;
it never places orders, touches MT5 state, or reads/writes any Settings flag.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

from xtrade.quant.backtest import backtest

# ── Canonical, PINNED validation config (edit deliberately, then --update-baseline) ──
SYMBOL          = "GOLDm#"
TIMEFRAME       = "H4"
DATE_FROM       = datetime(2021, 6, 22)   # known-good start (broker has H4 + warmup here)
DATE_TO         = datetime(2026, 6, 1)    # FIXED past end -> deterministic (NOT today)
MIN_CONFIDENCE  = 65                      # the live structural-SL guardrail floor
ACCOUNT_BALANCE = 1000.0
RISK_PERCENT    = 1.0                     # == live Settings default at build time (2026-06-22)
SL_ATR_MULT     = 1.5
TP_ATR_MULT     = 3.0
MAX_HOLDTIME    = 80
WARMUP_BARS     = 200
USE_SMC_DERATE  = True                    # SMC trap-veto is LIVE (enable_smc_confluence=True)

SEVEN_FILTERS = dict(
    use_regime_filter=True,
    use_volume_veto=True,
    use_htf_filter=True,
    use_kill_zone=True,
    use_asym_sizing=True,
    use_partial_tp=True,
    use_trailing_stop=True,
)
ARMS = {"lean": {}, "full7": dict(SEVEN_FILTERS)}

BASELINE_PATH = Path(__file__).resolve().parent / "structural_ab_baseline.json"
_METRICS = ("trades", "net", "ret", "pf", "dd", "sharpe", "struct_computes")
_TOL = 1e-6


def _run_arm(arm_filters: dict, structural: bool) -> dict:
    kw = dict(
        symbol=SYMBOL, timeframe=TIMEFRAME, date_range=(DATE_FROM, DATE_TO),
        warmup_bars=WARMUP_BARS, min_confidence=MIN_CONFIDENCE,
        sl_atr_mult=SL_ATR_MULT, tp_atr_mult=TP_ATR_MULT,
        max_holdtime_bars=MAX_HOLDTIME, account_balance=ACCOUNT_BALANCE,
        risk_percent=RISK_PERCENT, use_smc_derate=USE_SMC_DERATE,
        use_structural_sl=structural,
    )
    kw.update(arm_filters)
    r = backtest(**kw)
    s, ft = r.stats, (r.filters_telemetry or {})
    return {
        "trades": s["total"],
        "net": round(s["net_pnl"], 2),
        "ret": round(s.get("return_pct", 0.0), 4),
        "pf": s["profit_factor"],
        "dd": round(s.get("max_drawdown_pct", 0.0), 4),
        "sharpe": s["sharpe"],
        # NOTE: struct_computes counts structural-SL COMPUTATIONS during signal
        # evaluation (pre-sizing), not executed-trade fires -- a diagnostic, not a fill count.
        "struct_computes": ft.get("struct_sl", 0),
    }


def run_all() -> dict:
    out = {}
    for arm, filt in ARMS.items():
        for tag, structural in (("OFF", False), ("ON", True)):
            out[f"{arm}__{tag}"] = _run_arm(filt, structural)
    return out


def manifest() -> dict:
    return dict(
        symbol=SYMBOL, timeframe=TIMEFRAME,
        date_from=DATE_FROM.isoformat(), date_to=DATE_TO.isoformat(),
        min_confidence=MIN_CONFIDENCE, account_balance=ACCOUNT_BALANCE,
        risk_percent=RISK_PERCENT, sl_atr_mult=SL_ATR_MULT, tp_atr_mult=TP_ATR_MULT,
        max_holdtime_bars=MAX_HOLDTIME, warmup_bars=WARMUP_BARS,
        use_smc_derate=USE_SMC_DERATE, seven_filters=sorted(SEVEN_FILTERS),
    )


def _diffs(cur: dict, base: dict) -> list:
    out = []
    for arm_key, base_row in base.items():
        cur_row = cur.get(arm_key, {})
        for m in _METRICS:
            cv, bv = cur_row.get(m), base_row.get(m)
            if isinstance(bv, (int, float)) and isinstance(cv, (int, float)):
                if abs(float(cv) - float(bv)) > _TOL:
                    out.append(f"{arm_key}.{m}: {cv} != {bv} (baseline)")
            elif cv != bv:
                out.append(f"{arm_key}.{m}: {cv} != {bv} (baseline)")
    return out


def _print_table(results: dict) -> None:
    print("\n=== Structural-SL A/B  (5y GOLDm# H4, conf>=65, SMC on, $1000, risk-based) ===")
    for arm in ARMS:
        o, n = results[f"{arm}__OFF"], results[f"{arm}__ON"]
        print(f"  {arm:6}: trades {o['trades']}->{n['trades']} | "
              f"net ${o['net']:.0f}->${n['net']:.0f} | "
              f"ret {o['ret']:+.1f}%->{n['ret']:+.1f}% | "
              f"PF {o['pf']}->{n['pf']} | "
              f"maxDD {o['dd']:.1f}%->{n['dd']:.1f}% | "
              f"sharpe {o['sharpe']}->{n['sharpe']}")


def _print_verdict(results: dict) -> None:
    print("\n=== Structural off->on delta (does the edge help this arm?) ===")
    for arm in ARMS:
        o, n = results[f"{arm}__OFF"], results[f"{arm}__ON"]
        d_net, d_pf, d_dd = n["net"] - o["net"], n["pf"] - o["pf"], n["dd"] - o["dd"]
        fires = n["struct_computes"]
        if fires == 0 or abs(d_net) < 1.0:
            verdict = "INERT (negligible net effect -- structural rarely/never active here)"
        elif d_net >= 0 and d_dd <= 1e-9:
            verdict = "PARETO+ (net up, drawdown not worse)"
        elif d_net <= 0 and d_dd >= 0:
            verdict = "WORSE (net down AND drawdown up)"
        else:
            verdict = "MIXED (a trade-off -- judge against the KPI)"
        print(f"  {arm:6}: dNet ${d_net:+.2f}  dPF {d_pf:+.3f}  dMaxDD {d_dd:+.2f}pp  "
              f"computes={fires}  => {verdict}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Reproducible structural-SL A/B validation harness.")
    ap.add_argument("--update-baseline", action="store_true",
                    help="run, then (over)write the committed baseline JSON")
    ap.add_argument("--json", action="store_true", help="also emit machine-readable JSON")
    args = ap.parse_args(argv)

    print("Config manifest:", json.dumps(manifest()), flush=True)
    results = run_all()
    _print_table(results)
    _print_verdict(results)

    payload = {"manifest": manifest(), "results": results}
    if args.json:
        print("\n" + json.dumps(payload, indent=2))

    if args.update_baseline:
        BASELINE_PATH.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        print(f"\n[baseline written] {BASELINE_PATH}")
        return 0

    if not BASELINE_PATH.exists():
        print(f"\n[no committed baseline] run once with --update-baseline to establish "
              f"{BASELINE_PATH.name}")
        return 0

    base = json.loads(BASELINE_PATH.read_text(encoding="utf-8"))
    if base.get("manifest") != manifest():
        print("\n[CONFIG CHANGED] pinned constants differ from the committed baseline manifest "
              "-- re-baseline deliberately with --update-baseline.")
        return 2
    diffs = _diffs(results, base.get("results", {}))
    if diffs:
        print("\n[X DIVERGENCE from committed baseline]")
        for d in diffs:
            print("   ", d)
        return 1
    print("\n[OK reproducible -- results match the committed baseline exactly]")
    return 0


if __name__ == "__main__":
    sys.exit(main())
