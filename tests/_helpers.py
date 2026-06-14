"""Shared test helpers — fixture loaders + tolerant comparison + simple runner."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

FIXTURES_DIR = Path(__file__).parent / "fixtures"


# ─── Fixture loading ─────────────────────────────────────────────────────────

def load_ohlcv(name: str) -> pd.DataFrame:
    """Load an OHLCV fixture as a DataFrame.

    `name` is one of 'h4' / 'd' / 'w' / 'm'.
    """
    path = FIXTURES_DIR / f"ohlcv_{name}.json"
    with open(path, "r", encoding="utf-8") as f:
        records = json.load(f)
    df = pd.DataFrame(records)
    if "time" in df.columns:
        df["time"] = pd.to_datetime(df["time"])
    return df


def load_expected(module: str) -> dict:
    """Load expected outputs JSON for a module name (e.g. 'indicators')."""
    path = FIXTURES_DIR / f"expected_{module}.json"
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


# ─── Tolerant comparison ─────────────────────────────────────────────────────

def close_enough(got, expected, *, abs_tol=0.01, rel_tol=1e-6, path="") -> tuple[bool, str]:
    """Compare two values with float tolerance, recursing into dict/list.

    Returns (ok, mismatch_explanation). On ok=True, mismatch is "".
    Coerces numpy scalars to native Python types so that np.int64(-1) compares
    equal to Python -1, etc.
    """
    # Coerce numpy scalars
    if isinstance(got, (np.bool_,)): got = bool(got)
    elif isinstance(got, np.integer): got = int(got)
    elif isinstance(got, np.floating): got = float(got)
    if isinstance(expected, (np.bool_,)): expected = bool(expected)
    elif isinstance(expected, np.integer): expected = int(expected)
    elif isinstance(expected, np.floating): expected = float(expected)

    if isinstance(expected, dict):
        if not isinstance(got, dict):
            return False, f"{path}: expected dict, got {type(got).__name__}"
        expected_keys = set(expected.keys())
        got_keys = set(got.keys())
        if expected_keys != got_keys:
            extra = got_keys - expected_keys
            missing = expected_keys - got_keys
            return False, f"{path}: keys mismatch (extra={extra}, missing={missing})"
        for k in expected_keys:
            ok, msg = close_enough(got[k], expected[k], abs_tol=abs_tol, rel_tol=rel_tol,
                                    path=f"{path}.{k}" if path else k)
            if not ok:
                return False, msg
        return True, ""

    if isinstance(expected, list):
        if not isinstance(got, (list, tuple)):
            return False, f"{path}: expected list, got {type(got).__name__}"
        if len(got) != len(expected):
            return False, f"{path}: length mismatch (got {len(got)}, expected {len(expected)})"
        for i, (g, e) in enumerate(zip(got, expected)):
            ok, msg = close_enough(g, e, abs_tol=abs_tol, rel_tol=rel_tol,
                                    path=f"{path}[{i}]")
            if not ok:
                return False, msg
        return True, ""

    if expected is None:
        if got is None or (isinstance(got, float) and got != got):  # NaN
            return True, ""
        return False, f"{path}: expected None, got {got!r}"

    if isinstance(expected, bool):
        # bools must match exactly (and not get caught by the numeric branch)
        if bool(got) == bool(expected):
            return True, ""
        return False, f"{path}: expected {expected}, got {got!r}"

    if isinstance(expected, (int, float)):
        if not isinstance(got, (int, float)):
            return False, f"{path}: expected numeric ({expected}), got {got!r}"
        if got != got:  # NaN
            return False, f"{path}: got NaN, expected {expected}"
        diff = abs(got - expected)
        scale = max(abs(expected), 1.0)
        if diff <= abs_tol or diff / scale <= rel_tol:
            return True, ""
        return False, f"{path}: numeric mismatch got={got}, expected={expected}, diff={diff:.6f}"

    # Strings, etc.
    if got == expected:
        return True, ""
    return False, f"{path}: expected {expected!r}, got {got!r}"


# ─── Simple test runner ──────────────────────────────────────────────────────

class TestRunner:
    """Tiny runner: collects cases, reports pass/fail count, returns exit code.

    Use as::

        runner = TestRunner("indicators")
        runner.case("calc_pivot matches fixture", got=piv, expected=expected["calc_pivot"])
        sys.exit(runner.finish())
    """

    def __init__(self, name: str):
        self.name = name
        self.passes = 0
        self.fails = 0
        self.errors: list[str] = []

    def case(self, label: str, *, got=None, expected=None, condition: Optional[bool] = None,
              abs_tol=0.01, rel_tol=1e-6):
        """If `condition` is given, use it directly. Otherwise compare got/expected."""
        if condition is not None:
            ok = bool(condition)
            msg = "" if ok else "(condition False)"
        else:
            ok, msg = close_enough(got, expected, abs_tol=abs_tol, rel_tol=rel_tol)
        tag = "PASS" if ok else "FAIL"
        suffix = f" -- {msg}" if (not ok and msg) else ""
        print(f"  [{tag}] {label}{suffix}")
        if ok:
            self.passes += 1
        else:
            self.fails += 1
            self.errors.append(f"{label}: {msg}")

    def finish(self) -> int:
        print(f"\n[{self.name}] {self.passes} passed, {self.fails} failed")
        return 0 if self.fails == 0 else 1
