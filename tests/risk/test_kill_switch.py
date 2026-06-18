"""Tests for the consolidated kill-switch verdict + the KPI-anchored flatten
threshold (P1.4). Pure / deterministic: no broker, no MT5, no temp files
(``update_state=False`` + a non-existent log + in-process override)."""
from __future__ import annotations

import sys

try:
    from tests._runner import TestRunner        # MULTISCREEN dashboard suite
except ImportError:                              # engine suite
    from tests._helpers import TestRunner

from xtrade.config import Settings
from xtrade.risk import kill_switch as ks
from xtrade.risk.dd_circuit import reset_dd_state

_NOLOG = "__nonexistent_ks_test__.json"


def main() -> int:
    r = TestRunner("kill_switch")

    # ── KPI-anchored force-flat threshold (the P1.4 derivation) ─────────────
    s = Settings()
    r.case("dd_flatten_pct derived = KPI - margin (0.35 - 0.02 = 0.33)",
           condition=(abs(s.dd_flatten_pct - 0.33) < 1e-9))
    r.case("flatten sits strictly below the 35% MaxDD KPI",
           condition=(s.dd_flatten_pct < s.kpi_max_dd_fraction))
    r.case("flatten re-derives when the KPI changes (0.40 - 0.02 = 0.38)",
           condition=(abs(Settings(kpi_max_dd_fraction=0.40).dd_flatten_pct - 0.38) < 1e-9))
    r.case("a wider margin lowers the flatten (0.35 - 0.05 = 0.30)",
           condition=(abs(Settings(dd_safety_margin=0.05).dd_flatten_pct - 0.30) < 1e-9))
    r.case("explicit dd_flatten_pct overrides the derivation",
           condition=(abs(Settings(dd_flatten_pct=0.31).dd_flatten_pct - 0.31) < 1e-9))

    # ── Consolidated verdict tiers ──────────────────────────────────────────
    ks.clear_runtime_override(); ks.clear_persistent_override(); reset_dd_state()
    ks.force_flat()                                  # tier 0: in-process override
    v = ks.assess_kill_switch(mode="LIVE", trade_log_file=_NOLOG, update_state=False)
    r.case("override set -> blocked, tier OVERRIDE, flatten False",
           condition=(not v.allow and v.tier == "OVERRIDE" and v.flatten is False))

    ks.clear_runtime_override(); ks.clear_persistent_override(); reset_dd_state()
    v = ks.assess_kill_switch(mode="LIVE", trade_log_file=_NOLOG, update_state=False)
    r.case("clean state -> allow, tier OK",
           condition=(v.allow and v.tier == "OK"))

    return r.finish()


if __name__ == "__main__":
    sys.exit(main())
