"""Capital-floor validation tests (Section 2, recalibrated post-backtest).

The 35% MaxDD KPI is structurally unenforceable below a minimum balance
because the broker minimum lot (0.01) is a hard floor — a small account
cannot reduce position size, so it takes a fixed worst-case dollar
drawdown. The 8000-bar GOLDm# backtest measured that worst-case drawdown
at $107.34 for the upgraded strategy; with margin the config uses
``empirical_worst_dd_dollars = 130`` → floor = 130 / 0.35 ≈ $371.

These tests pin the validator against that empirically-calibrated floor.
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
    expected_floor = 130.0 / 0.35  # = 371.43
    r.case("default min_viable_balance ≈ $371.43",
           got=round(s.min_viable_balance(), 2),
           expected=round(expected_floor, 2))

    # Raising the empirical worst-case DD raises the floor proportionally.
    s_hi = Settings(empirical_worst_dd_dollars=200.0, allow_undercapitalized=True)
    r.case("empirical_worst_dd_dollars=200 → floor ≈ $571",
           got=round(s_hi.min_viable_balance(), 2),
           expected=round(200.0 / 0.35, 2))

    # A stricter KPI fraction raises the floor too.
    s_strict = Settings(kpi_max_dd_fraction=0.25, allow_undercapitalized=True)
    r.case("kpi_max_dd_fraction=0.25 → floor ≈ $520",
           got=round(s_strict.min_viable_balance(), 2),
           expected=round(130.0 / 0.25, 2))

    # ─── Construction-time rejection — the 3 sub-floor backtest accounts ────
    r.case("$100 account rejected (backtest DD was 107%)",
           condition=_rejected(account_balance=100.0))
    r.case("$150 account rejected (backtest DD was 72%)",
           condition=_rejected(account_balance=150.0))
    r.case("$200 account rejected (backtest DD was 54%)",
           condition=_rejected(account_balance=200.0))
    r.case("$300 account rejected (still below $371 floor)",
           condition=_rejected(account_balance=300.0))
    r.case("$371 account rejected (just below the floor)",
           condition=_rejected(account_balance=371.0))

    # ─── Above-floor accounts pass — the 3 KPI-passing backtest accounts ────
    for bal in (400.0, 500.0, 700.0, 1000.0, 10_000.0):
        try:
            ok = Settings(account_balance=bal)
            r.case(f"${int(bal)} account accepted (≥ floor)",
                   condition=ok.account_balance == bal)
        except CapitalFloorError:
            r.case(f"${int(bal)} account accepted (≥ floor)", condition=False)

    # ─── Override flag bypasses the floor ────────────────────────────────────
    try:
        s100 = Settings(account_balance=100.0, allow_undercapitalized=True)
        r.case("$100 + allow_undercapitalized=True accepted",
               condition=s100.account_balance == 100.0)
    except CapitalFloorError:
        r.case("$100 + allow_undercapitalized=True accepted", condition=False)

    ok, reason = Settings(account_balance=100.0,
                           allow_undercapitalized=True).validate_capital_floor()
    r.case("override returns ok=True with OK(override) reason",
           condition=ok and "override" in reason.lower())

    # The rejection message must name the recalibrated floor + the cause.
    ok, _ = Settings().validate_capital_floor()  # default $10k → ok
    r.case("default account validate_capital_floor → OK", condition=ok)
    # Build an undercapitalized instance, then flip the override off so
    # validate_capital_floor() returns the rejection message.
    s_probe = Settings(account_balance=100.0, allow_undercapitalized=True)
    object.__setattr__(s_probe, "allow_undercapitalized", False)
    ok2, msg2 = s_probe.validate_capital_floor()
    r.case("reject message cites the minimum-lot cause",
           condition=(not ok2 and "minimum lot" in msg2))
    r.case("reject message cites the $371 floor",
           condition="371" in msg2)

    # ─── Mutation-time rejection ─────────────────────────────────────────────
    s_default = Settings()
    rejected = False
    try:
        s_default.account_balance = 250.0
    except CapitalFloorError:
        rejected = True
    r.case("mutating account_balance to $250 (sub-floor) raises",
           condition=rejected)

    # Recovering by setting the override first is the documented escape.
    s_recover = Settings()
    s_recover.allow_undercapitalized = True
    s_recover.account_balance = 100.0  # now passes
    r.case("override-first then low balance passes",
           condition=s_recover.account_balance == 100.0)

    # ─── Backtest consistency: the floor matches the empirical KPI split ────
    # $500/$700/$1000 passed the KPI in the backtest → must be accepted.
    # $100/$150/$200 failed → must be rejected. Already covered above; this
    # is the explicit "floor agrees with the backtest" assertion.
    floor = Settings().min_viable_balance()
    backtest_pass = [500.0, 700.0, 1000.0]
    backtest_fail = [100.0, 150.0, 200.0]
    r.case("floor accepts every KPI-passing backtest account",
           condition=all(b >= floor for b in backtest_pass))
    r.case("floor rejects every KPI-failing backtest account",
           condition=all(b < floor for b in backtest_fail))

    return r.finish()


if __name__ == "__main__":
    sys.exit(main())
