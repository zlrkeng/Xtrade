"""Golden tests for the pyramiding guard (classify_entry).

The TP1 / break-even / swing-trail logic lives in (and is tested via) the shared
``TrailingStopManager`` — see ``tests/risk/test_partial_tp.py`` and
``test_trailing_stop.py``. This module covers the one piece that manager lacks:
the pyramiding cap + half-risk-on-adds guard.
"""
from __future__ import annotations

import sys

try:
    from tests._runner import TestRunner        # MULTISCREEN dashboard suite
except ImportError:                              # engine suite
    from tests._helpers import TestRunner

from xtrade.risk.trade_manager import classify_entry


def main() -> int:
    r = TestRunner("trade_manager")

    v = classify_entry(0, max_concurrent_positions=3, pyramid_add_risk_factor=0.5)
    r.case("0 open -> first position, full risk",
           condition=(v.allowed and not v.is_add and v.risk_factor == 1.0))

    v = classify_entry(1, max_concurrent_positions=3, pyramid_add_risk_factor=0.5)
    r.case("1 open -> add at half risk",
           condition=(v.allowed and v.is_add and v.risk_factor == 0.5))

    v = classify_entry(2, max_concurrent_positions=3, pyramid_add_risk_factor=0.5)
    r.case("2 open -> still an add at half risk",
           condition=(v.allowed and v.is_add and v.risk_factor == 0.5))

    v = classify_entry(3, max_concurrent_positions=3, pyramid_add_risk_factor=0.5)
    r.case("3 open (cap) -> blocked, risk 0",
           condition=(not v.allowed and v.risk_factor == 0.0))

    v = classify_entry(1, max_concurrent_positions=1, pyramid_add_risk_factor=0.5)
    r.case("cap=1 -> a 2nd entry is blocked (no pyramiding)",
           condition=(not v.allowed))

    # Defaults come from Settings (max_concurrent_positions=3, pyramid_add_risk_factor=0.5)
    r.case("defaults: 0 open -> full risk",
           condition=(classify_entry(0).risk_factor == 1.0))
    r.case("defaults: 1 open -> half risk add",
           condition=(classify_entry(1).risk_factor == 0.5 and classify_entry(1).is_add))

    return r.finish()


if __name__ == "__main__":
    sys.exit(main())
