"""Property tests for the adaptive Matrix layer.

These are NOT golden-value cases — they pin behavioral *properties* of the
new Matrix math (EWMA + Wilson CI) so refactors can't silently break them.
The golden-value cases continue to live in ``test_probability.py``.

Properties verified
-------------------
1. Wilson CI is a proper interval: lower ≤ center ≤ upper, all in [0, 1].
2. Wilson interval narrows as N_eff grows.
3. **Small-sample penalty** — the spec requirement: 67% from 50 samples
   reports a smaller adjusted score than 67% from 250 samples.
4. EWMA weighting actually moves the point estimate when recent and old
   sub-windows disagree.
5. Regime label changes ``alpha`` and therefore ``N_eff``.
6. Backward-compatible 4-tuple shape: ``probs, counts, eligible, total``
   unpacks cleanly from ``calc_matrix_probs``.
7. Decoupling from ATLAS: ``xtrade.quant.matrix`` must not import
   ``xtrade.quant.probability`` (the Matrix may not reach into ATLAS).
8. ATLAS source bodies are byte-identical to a frozen baseline (so anyone
   editing ``probability.py`` can't accidentally touch an ATLAS function
   without this test screaming).
"""
import ast
import hashlib
import sys

from tests._helpers import TestRunner, load_ohlcv
from xtrade.quant.indicators import calc_mr_ms, calc_pivot
from xtrade.quant.matrix import (
    DEFAULT_CONFIG, MatrixConfig, calc_matrix_probs, calc_matrix_probs_full,
    calc_matrix_steps_full, wilson_score_interval,
)


# Frozen hashes of ATLAS function bodies (taken with ast.unparse → sha256[:12]).
# If any of these change, ATLAS math has drifted — refuse the change.
ATLAS_FROZEN_HASHES = {
    "find_cz":                    "ba8da8da1548",
    "calc_prob_hl":               "50e825b02c6f",
    "calc_level_probs":           "606e5313658f",
    "calc_prob_accuracy":         "1793500fa1d1",
    "calc_step_probs":            "64c32f88a219",
    "calc_step_from_touch_probs": "798e4b2f5fc0",
    "calc_step_count":            "5d1685b98935",
    "calc_nearest_pivot":         "2b1d2ac717de",
    "calc_live_probs":            "c2fdc58ac8c7",
}


def _hash_function_body(path: str, name: str) -> str:
    with open(path, "r", encoding="utf-8") as f:
        tree = ast.parse(f.read())
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return hashlib.sha256(ast.unparse(node).encode()).hexdigest()[:12]
    return ""


def main():
    r = TestRunner("matrix")

    # ─── 1. Wilson interval is a proper CI ────────────────────────────────────
    for p_hat, n in [(0.0, 100), (0.5, 100), (1.0, 100), (0.67, 50), (0.67, 250)]:
        c, lo, hi = wilson_score_interval(p_hat, n)
        r.case(f"wilson({p_hat},{n}) bounded [0,1] and lo≤c≤hi",
               condition=(0.0 <= lo <= c <= hi <= 1.0))

    # Degenerate inputs return zeros, never raise
    c, lo, hi = wilson_score_interval(0.5, 0)
    r.case("wilson n=0 returns (0,0,0)", condition=(c == 0.0 and lo == 0.0 and hi == 0.0))
    c, lo, hi = wilson_score_interval(float("nan"), 100)
    r.case("wilson p=NaN returns (0,0,0)", condition=(c == 0.0 and lo == 0.0 and hi == 0.0))

    # ─── 2. Interval narrows as N_eff grows ───────────────────────────────────
    _, lo50, hi50 = wilson_score_interval(0.5, 50)
    _, lo500, hi500 = wilson_score_interval(0.5, 500)
    r.case("CI narrows as N_eff grows", condition=(hi500 - lo500) < (hi50 - lo50))

    # ─── 3. Small-sample penalty (the spec requirement) ───────────────────────
    _, lo_67_50, _ = wilson_score_interval(0.67, 50)
    _, lo_67_250, _ = wilson_score_interval(0.67, 250)
    r.case("67% @ 50 < 67% @ 250 (Wilson lower bound)",
           condition=lo_67_50 < lo_67_250)
    # Concrete numeric anchor: known values for the user-facing spec
    r.case("67% @ 50 Wilson lower ≈ 0.529",
           got=round(lo_67_50, 3), expected=0.529)
    r.case("67% @ 250 Wilson lower ≈ 0.610",
           got=round(lo_67_250, 3), expected=0.610)

    # ─── 4. EWMA changes the point estimate when recent ≠ old ─────────────────
    df_d = load_ohlcv("d")
    piv = calc_pivot(df_d.iloc[-2])
    mr_ms = calc_mr_ms(piv)

    uniform_cfg = MatrixConfig(half_life_bars=0)        # α = 0 → uniform
    aggressive_cfg = MatrixConfig(half_life_bars=20)    # α ≈ 0.035 → short memory

    res_uniform = calc_matrix_probs_full(df_d, piv, mr_ms, lookback=250, config=uniform_cfg)
    res_aggressive = calc_matrix_probs_full(df_d, piv, mr_ms, lookback=250, config=aggressive_cfg)

    r.case("uniform N_eff == total walked",
           condition=abs(res_uniform.n_eff - res_uniform.total) <= 1.0)
    r.case("aggressive N_eff < uniform N_eff",
           condition=res_aggressive.n_eff < res_uniform.n_eff)

    diffs = [abs(res_uniform.point_estimate[k] - res_aggressive.point_estimate[k])
             for k in res_uniform.point_estimate]
    r.case("EWMA moves at least one point estimate by ≥ 1pp",
           condition=max(diffs) >= 1.0)

    # ─── 5. Regime label changes alpha + N_eff ────────────────────────────────
    res_low = calc_matrix_probs_full(df_d, piv, mr_ms, lookback=250, vol_regime="LOW")
    res_high = calc_matrix_probs_full(df_d, piv, mr_ms, lookback=250, vol_regime="HIGH")
    res_extreme = calc_matrix_probs_full(df_d, piv, mr_ms, lookback=250, vol_regime="EXTREME")
    r.case("LOW regime: alpha < HIGH regime alpha",
           condition=res_low.alpha < res_high.alpha < res_extreme.alpha)
    r.case("LOW regime: N_eff > HIGH > EXTREME (less weight on old data → fewer effective samples)",
           condition=res_low.n_eff > res_high.n_eff > res_extreme.n_eff)
    r.case("regime label echoed in result",
           got=res_low.regime, expected="LOW")

    # ─── 6. Backward-compatible 4-tuple unpacks cleanly ───────────────────────
    probs, counts, eligible, total = calc_matrix_probs(df_d, piv, mr_ms, 250)
    r.case("tuple: probs is dict", condition=isinstance(probs, dict))
    r.case("tuple: counts is dict", condition=isinstance(counts, dict))
    r.case("tuple: eligible is int", condition=isinstance(eligible, int))
    r.case("tuple: total is int", condition=isinstance(total, int))
    r.case("tuple: probs keys cover all 13 Matrix levels",
           condition=set(probs.keys()) == {
               "pR1","pR2","pR3","pS1","pS2","pS3",
               "pMR1","pMR2","pMR3","pMS1","pMS2","pMS3","pPivot"})
    # Reported probabilities must be Wilson lower bounds: never exceed the point
    # estimate (in expectation; allowing ±1pp for int-rounding).
    rich = calc_matrix_probs_full(df_d, piv, mr_ms, lookback=250)
    over = [k for k in probs if probs[k] > rich.point_estimate[k] + 1]
    r.case("Wilson lower bounds ≤ point estimate (within 1pp rounding)",
           condition=len(over) == 0)

    # ─── 7. Decoupling: matrix.py must not import probability.py ──────────────
    # AST-level check so docstring mentions of "xtrade.quant.probability" don't
    # trigger false positives. We only flag actual import statements.
    import xtrade.quant.matrix as matrix_mod
    matrix_src = open(matrix_mod.__file__, encoding="utf-8").read()
    matrix_tree = ast.parse(matrix_src)
    imports = []
    for node in ast.walk(matrix_tree):
        if isinstance(node, ast.ImportFrom):
            imports.append(node.module or "")
        elif isinstance(node, ast.Import):
            imports.extend(alias.name for alias in node.names)
    forbidden = [m for m in imports if m and m.startswith("xtrade.quant.probability")]
    r.case("matrix.py does not import xtrade.quant.probability (AST check)",
           condition=len(forbidden) == 0)

    # ─── 8. ATLAS source bodies are byte-identical to frozen baseline ─────────
    prob_path = matrix_mod.__file__.replace("matrix.py", "probability.py")
    for name, expected_hash in ATLAS_FROZEN_HASHES.items():
        got_hash = _hash_function_body(prob_path, name)
        r.case(f"ATLAS frozen: {name}",
               got=got_hash, expected=expected_hash)

    # ─── 9. calc_matrix_steps_full exposes per-step CI payload ────────────────
    full_steps = calc_matrix_steps_full(df_d, piv, lookback=250)
    r.case("steps_full carries _meta", condition="_meta" in full_steps)
    r.case("steps_full._meta carries ci payload",
           condition="ci" in full_steps["_meta"] and "r1r2" in full_steps["_meta"]["ci"])
    ci = full_steps["_meta"]["ci"]["r1r2"]
    r.case("r1r2 CI is proper interval",
           condition=ci["lower"] <= ci["point"] <= ci["upper"])

    return r.finish()


if __name__ == "__main__":
    sys.exit(main())
