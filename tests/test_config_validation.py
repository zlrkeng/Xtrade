"""Capital-floor validation tests (Section 2, broker-verified spec).

The 35% MaxDD KPI is structurally unenforceable below a minimum balance
because the broker minimum lot (GOLDm# ``volume_min`` = 0.1) is a hard
floor — once the risk-% budget wants less than 0.1 lot the account takes a
fixed worst-case dollar drawdown. The 5-year GOLDm# backtest measured that
worst-case drawdown at $10.73 for the upgraded strategy under the
broker-verified 1.0/0.1 contract spec; with margin the config uses
``empirical_worst_dd_dollars = 15`` → floor = 15 / 0.35 ≈ $43.

(This supersedes the old 100/0.01 convention, which modeled a 1-oz minimum —
10x the real 0.1-oz floor — and so pinned a $107.34 DD and a $371 floor.)

These tests pin the validator against the recalibrated floor.
"""
from __future__ import annotations

import sys

from tests._helpers import TestRunner
from xtrade.config import CapitalFloorError, Settings


def _rejected(**kwargs) -> bool:
    """True if constructing Settings(**kwargs) raises CapitalFloorError."""
    try:
        Settings(**kwargs)
        return False
    except CapitalFloorError:
        return True


def main():
    r = TestRunner("config_validation")

    # ─── min_viable_balance formula (empirically calibrated) ─────────────────
    s = Settings()  # defaults — must be valid (default balance $10,000)
    expected_floor = 15.0 / 0.35  # = 42.86
    r.case("default min_viable_balance ≈ $42.86",
           got=round(s.min_viable_balance(), 2),
           expected=round(expected_floor, 2))

    # Raising the empirical worst-case DD raises the floor proportionally.
    s_hi = Settings(empirical_worst_dd_dollars=200.0, allow_undercapitalized=True)
    r.case("empirical_worst_dd_dollars=200 → floor ≈ $571",
           got=round(s_hi.min_viable_balance(), 2),
           expected=round(200.0 / 0.35, 2))

    # A stricter KPI fraction raises the floor too.
    s_strict = Settings(kpi_max_dd_fraction=0.25, allow_undercapitalized=True)
    r.case("kpi_max_dd_fraction=0.25 → floor ≈ $60",
           got=round(s_strict.min_viable_balance(), 2),
           expected=round(15.0 / 0.25, 2))

    # ─── Construction-time rejection — only genuinely tiny accounts ─────────
    # Below the ~$43 floor the fixed $10.73 min-lot DD exceeds 35%.
    r.case("$30 account rejected (below ~$43 floor)",
           condition=_rejected(account_balance=30.0))
    r.case("$40 account rejected (just below the floor)",
           condition=_rejected(account_balance=40.0))
    r.case("$42 account rejected (just below the floor)",
           condition=_rejected(account_balance=42.0))

    # ─── Above-floor accounts pass — incl. the now-viable $100–$300 tiers ───
    # Every modeled tier $100–$1000 held the 35% KPI after the spec fix.
    for bal in (43.0, 50.0, 100.0, 150.0, 200.0, 300.0, 500.0, 1000.0, 10_000.0):
        try:
            ok = Settings(account_balance=bal)
            r.case(f"${int(bal)} account accepted (≥ floor)",
                   condition=ok.account_balance == bal)
        except CapitalFloorError:
            r.case(f"${int(bal)} account accepted (≥ floor)", condition=False)

    # ─── Override flag bypasses the floor ────────────────────────────────────
    try:
        s30 = Settings(account_balance=30.0, allow_undercapitalized=True)
        r.case("$30 + allow_undercapitalized=True accepted",
               condition=s30.account_balance == 30.0)
    except CapitalFloorError:
        r.case("$30 + allow_undercapitalized=True accepted", condition=False)

    ok, reason = Settings(account_balance=30.0,
                           allow_undercapitalized=True).validate_capital_floor()
    r.case("override returns ok=True with OK(override) reason",
           condition=ok and "override" in reason.lower())

    # The rejection message must name the recalibrated floor + the cause.
    ok, _ = Settings().validate_capital_floor()  # default $10k → ok
    r.case("default account validate_capital_floor → OK", condition=ok)
    # Build an undercapitalized instance, then flip the override off so
    # validate_capital_floor() returns the rejection message.
    s_probe = Settings(account_balance=30.0, allow_undercapitalized=True)
    object.__setattr__(s_probe, "allow_undercapitalized", False)
    ok2, msg2 = s_probe.validate_capital_floor()
    r.case("reject message cites the minimum-lot cause",
           condition=(not ok2 and "minimum lot" in msg2))
    r.case("reject message cites the ~$43 floor",
           condition="43" in msg2)

    # ─── Mutation-time rejection ─────────────────────────────────────────────
    s_default = Settings()
    rejected = False
    try:
        s_default.account_balance = 40.0
    except CapitalFloorError:
        rejected = True
    r.case("mutating account_balance to $40 (sub-floor) raises",
           condition=rejected)

    # A $100 account is now ABOVE the floor — mutation must succeed.
    s_ok = Settings()
    s_ok.account_balance = 100.0
    r.case("mutating account_balance to $100 (above floor) passes",
           condition=s_ok.account_balance == 100.0)

    # Recovering by setting the override first is the documented escape.
    s_recover = Settings()
    s_recover.allow_undercapitalized = True
    s_recover.account_balance = 30.0  # now passes
    r.case("override-first then low balance passes",
           condition=s_recover.account_balance == 30.0)

    # ─── Backtest consistency: the floor matches the empirical KPI split ────
    # Under the broker-verified spec EVERY modeled tier $100–$1000 held the
    # 35% KPI → all must be accepted. Only genuinely tiny (<~$43) accounts fail.
    floor = Settings().min_viable_balance()
    backtest_pass = [100.0, 150.0, 200.0, 500.0, 700.0, 1000.0]
    backtest_fail = [10.0, 20.0, 40.0]
    r.case("floor accepts every KPI-passing backtest account ($100–$1000)",
           condition=all(b >= floor for b in backtest_pass))
    r.case("floor rejects sub-floor accounts (<~$43)",
           condition=all(b < floor for b in backtest_fail))

    return r.finish()


if __name__ == "__main__":
    sys.exit(main())
