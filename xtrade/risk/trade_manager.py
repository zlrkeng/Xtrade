"""Risk team — pyramiding guard (P1).

The textbook EXIT discipline (TP1 partial / break-even / swing-trailing) lives in
the battle-tested, stateful ``xtrade.risk.stops.TrailingStopManager`` — already
shared by paper trading and the backtester, and tested by ``test_partial_tp`` /
``test_trailing_stop``. This module holds the one piece that manager lacks: the
**pyramiding guard** for *new* entries.

``classify_entry(n_open, ...) -> AddVerdict``
    First position (full risk), an add (sized at ``pyramid_add_risk_factor`` x
    base risk), or blocked by the ``max_concurrent_positions`` cap. Its
    ``risk_factor`` is wired into the sizing path (``risk.sizing`` /
    ``workflow.pipeline``) so the textbook rule "<=3 positions, half-risk on
    adds" is actively enforced.

Part of the unified MUST_MATCH core (``xtrade.risk``): the divergence tripwire
keeps it byte-identical between the live engine and the read-only copilot. See
the vault analysis ``trade-manager-and-killswitch-design``.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from xtrade.config import DEFAULTS


@dataclass(frozen=True)
class AddVerdict:
    """Result of the pyramiding guard for a *new* order."""
    allowed: bool                 # may this order be placed at all?
    is_add: bool                  # is it an add (2nd+ position) vs the first?
    risk_factor: float            # multiply base risk by this when sizing
    n_open: int                   # open-position count seen
    reason: str


def classify_entry(n_open: int, *,
                   max_concurrent_positions: Optional[int] = None,
                   pyramid_add_risk_factor: Optional[float] = None) -> AddVerdict:
    """Pyramiding guard for a *new* order, given the current open-position count.

      * ``n_open == 0``        -> first position, full risk (``risk_factor = 1.0``).
      * ``1 <= n_open < cap``  -> an add; size at ``pyramid_add_risk_factor`` x base.
      * ``n_open >= cap``      -> blocked (``allowed = False``).

    The cap is the existing ``Settings.max_concurrent_positions`` — a single
    source of truth, no separate pyramiding cap (the hard count limit is also
    enforced independently in ``risk.exposure``; this guard adds the half-risk
    sizing for the adds the cap still permits).
    """
    cap = max_concurrent_positions if max_concurrent_positions is not None else DEFAULTS.max_concurrent_positions
    add_factor = pyramid_add_risk_factor if pyramid_add_risk_factor is not None else DEFAULTS.pyramid_add_risk_factor
    n = int(n_open)

    if n <= 0:
        return AddVerdict(allowed=True, is_add=False, risk_factor=1.0, n_open=n,
                          reason="first position - full risk")
    if n >= cap:
        return AddVerdict(allowed=False, is_add=True, risk_factor=0.0, n_open=n,
                          reason=f"pyramiding cap reached ({n} >= {cap} open)")
    return AddVerdict(allowed=True, is_add=True, risk_factor=float(add_factor), n_open=n,
                      reason=f"add #{n + 1} - risk x {add_factor:g}")
