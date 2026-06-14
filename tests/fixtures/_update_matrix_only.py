"""Surgically update only the Matrix entries in expected_probability.json.

Unlike ``_generate.py``, this script does NOT re-fetch OHLCV from MT5 and
does NOT touch the ATLAS expected values. It reads the existing OHLCV
fixtures, recomputes ``calc_matrix_probs`` and ``calc_matrix_steps`` only,
and writes those two entries back into the existing JSON, leaving every
other key byte-identical.

Use this whenever the Matrix math changes (EWMA half-life, regime
multipliers, CI confidence z, ...). Use ``_generate.py`` only when you
deliberately want to refresh the underlying OHLCV snapshot — that
necessarily moves every expected value.

Run from the repo root::

    python -m tests.fixtures._update_matrix_only
"""
from __future__ import annotations

import json
from pathlib import Path

from tests._helpers import load_ohlcv
from xtrade.quant.indicators import calc_mr_ms, calc_pivot
from xtrade.quant.probability import calc_matrix_probs, calc_matrix_steps

FIXTURES = Path(__file__).parent
TARGET = FIXTURES / "expected_probability.json"

# Keys this script is allowed to overwrite. Anything else stays untouched.
MATRIX_KEYS = ("calc_matrix_probs", "calc_matrix_steps")


def _round_recursive(obj, ndigits: int = 2):
    """Mirror _generate.py's rounding so the two scripts produce identical bytes."""
    if isinstance(obj, dict):
        return {k: _round_recursive(v, ndigits) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_round_recursive(v, ndigits) for v in obj]
    if isinstance(obj, float):
        return round(obj, ndigits)
    return obj


def main() -> int:
    if not TARGET.exists():
        print(f"[ERROR] {TARGET} not found. Run _generate.py first.")
        return 1

    # Load OHLCV that's already on disk — never re-fetch.
    df_d = load_ohlcv("d")
    piv = calc_pivot(df_d.iloc[-2])
    mr_ms = calc_mr_ms(piv)

    # Compute new Matrix expected values.
    mx_probs, mx_counts, mx_eligible, mx_total = calc_matrix_probs(df_d, piv, mr_ms, 250)
    mx_steps = calc_matrix_steps(df_d, piv, 250)

    new_entries = _round_recursive({
        "calc_matrix_probs": {
            "probs": mx_probs,
            "counts": mx_counts,
            "eligible": mx_eligible,
            "total": mx_total,
        },
        "calc_matrix_steps": mx_steps,
    })

    # Load existing JSON, overwrite only the Matrix keys, preserve everything else.
    with open(TARGET, "r", encoding="utf-8") as f:
        expected = json.load(f)

    changes = []
    for k in MATRIX_KEYS:
        if k not in expected:
            print(f"[WARN] key {k!r} not in {TARGET.name} — adding")
        old = expected.get(k)
        expected[k] = new_entries[k]
        if old != new_entries[k]:
            changes.append(k)

    with open(TARGET, "w", encoding="utf-8") as f:
        json.dump(expected, f, indent=2, ensure_ascii=False)
        f.write("\n")

    if changes:
        print(f"[OK] Updated {len(changes)} Matrix entries in {TARGET.name}: {', '.join(changes)}")
    else:
        print(f"[OK] Matrix entries already current; no changes written to {TARGET.name}")
    print(f"[OK] All non-Matrix keys preserved byte-identically.")
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
