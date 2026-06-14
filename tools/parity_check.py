"""Verify the canonical engine reproduces a captured snapshot exactly (Phase 3, Step 2).

Replays a snapshot (tools/capture_snapshot) through SnapshotDataSource into
analyze(), and diffs the result against the snapshot's stored reference,
field by field. PASS proves the engine is deterministic on those exact inputs —
i.e. given the same live frames the dashboard had, the backend produces the
identical pivots, levels and probabilities: **exact price parity on demand.**

Time-dependent gate fields (news / session / clock) are intentionally NOT part
of price parity — they move with wall-clock, not the frames — so the snapshot
never stored them.

Run:
    python -m tools.parity_check snapshots/GOLDm__20260614T2116.json
    python -m tools.parity_check <snap> --abs-tol 0.01
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from xtrade.config import Settings
from xtrade.engineering.datasource import SnapshotDataSource
from xtrade.quant.analysis import analyze

# Force UTF-8 stdout so the ✓ prints on legacy consoles (e.g. Windows cp874).
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass


def _close(got, exp, abs_tol, rel_tol=1e-6, path=""):
    """Tolerant deep compare → (ok, first-mismatch message)."""
    if isinstance(exp, dict):
        if not isinstance(got, dict):
            return False, f"{path}: {type(got).__name__} != dict"
        if set(got) != set(exp):
            return False, f"{path}: keys differ (extra={set(got)-set(exp)}, missing={set(exp)-set(got)})"
        for k in exp:
            ok, m = _close(got[k], exp[k], abs_tol, rel_tol, f"{path}.{k}" if path else str(k))
            if not ok:
                return False, m
        return True, ""
    if isinstance(exp, list):
        if not isinstance(got, list) or len(got) != len(exp):
            return False, f"{path}: list length/type mismatch"
        for i, (g, e) in enumerate(zip(got, exp)):
            ok, m = _close(g, e, abs_tol, rel_tol, f"{path}[{i}]")
            if not ok:
                return False, m
        return True, ""
    if isinstance(exp, bool):
        return (bool(got) == exp), ("" if bool(got) == exp else f"{path}: {got} != {exp}")
    if isinstance(exp, (int, float)):
        try:
            g = float(got)
        except (TypeError, ValueError):
            return False, f"{path}: {got!r} not numeric"
        d = abs(g - float(exp)); scale = max(abs(float(exp)), 1.0)
        ok = d <= abs_tol or d / scale <= rel_tol
        return ok, ("" if ok else f"{path}: {g} != {exp} (Δ{d:.6f})")
    return (got == exp), ("" if got == exp else f"{path}: {got!r} != {exp!r}")


def check(path, abs_tol=0.01):
    snap = json.loads(Path(path).read_text(encoding="utf-8"))
    meta = snap["meta"]
    symbol = meta["symbol"]; prob = meta.get("prob_symbol", symbol)
    s = Settings(**meta["settings"])
    src = SnapshotDataSource(snap)
    a = analyze(
        df_h4=src.get_ohlcv(symbol, s.timeframe, s.bars),
        df_d=src.get_daily_ohlcv(symbol, 400),
        df_w=src.get_weekly_ohlcv(symbol, 60),
        df_m=src.get_monthly_ohlcv(symbol, 36),
        df_d_prob=src.get_daily_ohlcv(prob, 400),
        df_m15=src.get_ohlcv(symbol, "M15", 100),
        mtf_data=snap.get("mtf_data"), td_mtf=snap.get("td_mtf"),
        settings=s, vrvp_bins=meta.get("vrvp_bins", 24),
    )
    ref = snap["reference"]
    mism = []
    for k in ref:
        ok, m = _close(getattr(a, k, None), ref[k], abs_tol, path=k)
        if not ok:
            mism.append(m)
    return snap, mism


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    abs_tol = 0.01
    if "--abs-tol" in argv:
        i = argv.index("--abs-tol"); abs_tol = float(argv[i + 1]); del argv[i:i + 2]
    if not argv:
        print("usage: python -m tools.parity_check <snapshot.json> [--abs-tol T]")
        return 2

    snap, mism = check(argv[0], abs_tol)
    m = snap["meta"]; r = snap["reference"]; dp = r["d_piv"]
    print(f"PARITY CHECK · {m['symbol']} · captured {m['captured_utc']} · source {m['source']}")
    print(f"  pivot P={dp.get('P')}  R1={dp.get('R1')} S1={dp.get('S1')}  "
          f"signal={r['signal']} conf={r['confidence']}  up/dn={r['p_up']}/{r['p_down']}")
    if not mism:
        print(f"  RESULT: PARITY OK ✓  ({len(r)} price/probability fields reproduced, abs_tol={abs_tol})")
        return 0
    print(f"  RESULT: {len(mism)} MISMATCH(es) — engine drifted from the snapshot:")
    for msg in mism[:25]:
        print(f"    - {msg}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
