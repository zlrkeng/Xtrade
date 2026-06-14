"""Golden-value test for xtrade.quant.decision.ai_decision_engine.

Uses a synthetic, frozen input set so the test is deterministic regardless
of broker state or fixture date. The same inputs are baked into
_generate.py::compute_expected_decision().
"""
import sys

from tests._helpers import TestRunner, load_expected
from xtrade.quant.decision import ai_decision_engine


# These inputs MUST match _generate.py::compute_expected_decision() exactly.
TOOL_SCORES = [
    {"name": "Trend H4",     "bias": "BULL",    "weight": 3, "bull_pct": 65, "icon": "T",  "detail": "trend"},
    {"name": "MTF Trend",    "bias": "BULL",    "weight": 3, "bull_pct": 60, "icon": "M",  "detail": "mtf"},
    {"name": "Prob H/L",     "bias": "NEUTRAL", "weight": 2, "bull_pct": 55, "icon": "P",  "detail": "prob"},
    {"name": "VWAP",         "bias": "BULL",    "weight": 2, "bull_pct": 58, "icon": "V",  "detail": "vwap"},
    {"name": "Pivot",        "bias": "BULL",    "weight": 2, "bull_pct": 62, "icon": "Y",  "detail": "pivot"},
    {"name": "ICT Zones",    "bias": "BULL",    "weight": 3, "bull_pct": 70, "icon": "I",  "detail": "ict"},
    {"name": "VRVP",         "bias": "NEUTRAL", "weight": 2, "bull_pct": 50, "icon": "R",  "detail": "vrvp"},
    {"name": "Volume",       "bias": "BULL",    "weight": 3, "bull_pct": 72, "icon": "Vo", "detail": "vol"},
    {"name": "TD Sequential","bias": "NEUTRAL", "weight": 2, "bull_pct": 50, "icon": "D",  "detail": "td"},
    {"name": "Fib D1+W1",    "bias": "BULL",    "weight": 3, "bull_pct": 60, "icon": "F",  "detail": "fib"},
]


def main():
    r = TestRunner("decision")
    expected = load_expected("decision")

    result = ai_decision_engine(
        tool_scores=TOOL_SCORES,
        weighted_bull=62.0,
        news_status="CLEAR", vol_regime="NORMAL", vol_scale=1.0,
        sess_active=True, sess_overlap=False,
        ms={"phase": "IMPULSE", "bos_count": 3, "bos_dir": "BULL", "choch": False},
        live_pct=20.0, gate_thr=50,
        trend_dir="UP", conf_grade="HIGH",
        curr_price=4500.0,
        d_piv={"P": 4500, "R1": 4520, "R2": 4540, "R3": 4560, "S1": 4480, "S2": 4460, "S3": 4440},
        mr_ms={"MR1": 4510, "MR2": 4530, "MR3": 4550, "MS1": 4490, "MS2": 4470, "MS3": 4450},
        atr_floor=15.0,
    )
    # Drop 'reasons' to match the fixture (which also dropped it for stability)
    trimmed = {k: v for k, v in result.items() if k != "reasons"}
    r.case("ai_decision_engine", got=trimmed, expected=expected)

    return r.finish()


if __name__ == "__main__":
    sys.exit(main())
