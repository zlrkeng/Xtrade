"""Risk team — TradeManager: the pure trade-management decision core (P1).

The textbook exit discipline — TP1 partial close, stop-to-break-even, and
swing-trailing — plus the pyramiding guard, expressed ONCE as pure, stateless
functions so paper trading, the bar-replay simulator, the backtest engine, and
(P1.5) live execution all enforce the *same* rules. No broker, no MT5, no I/O:
callers translate the returned plan into the side-effects appropriate to their
mode (a limit/partial fill in a sim, a TRADE_ACTION_SLTP modify live).

This module is part of the unified MUST_MATCH core (``xtrade.risk``): the
divergence tripwire (``tests/test_engine_parity.py``) keeps it byte-identical
between the live engine (C:\\Xtrade) and the read-only copilot (C:\\MULTISCREEN).
See the vault design analysis ``trade-manager-and-killswitch-design``.

Decision surface
----------------
``plan_management(position, market, ...) -> list[ManagementAction]``
    Given one open position's state + a market snapshot, return the ordered,
    idempotent management plan (partial-close at TP1, move stop to break-even,
    trail the stop behind the latest protected swing).

``classify_entry(n_open, ...) -> AddVerdict``
    Pyramiding guard for a *new* order: first position (full risk), an add
    (sized at ``pyramid_add_risk_factor`` x base), or blocked by the
    ``max_concurrent_positions`` cap.

All thresholds default to :class:`xtrade.config.Settings` (``DEFAULTS``) so the
knobs live in one place; pass explicit values to override per call / per asset.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from xtrade.config import DEFAULTS


# ─── Action vocabulary ───────────────────────────────────────────────────────
PARTIAL_CLOSE = "PARTIAL_CLOSE"   # close `fraction` of the CURRENT lot at `price`
MOVE_SL = "MOVE_SL"               # move the stop to `price` (break-even step)
TRAIL_SL = "TRAIL_SL"             # trail the stop to `price` (behind a swing)


@dataclass(frozen=True)
class ManagementAction:
    """One management instruction. The adapter (live/paper/backtest) executes it
    at the price appropriate to its mode (limit fill at ``price``, or market)."""
    kind: str                     # PARTIAL_CLOSE | MOVE_SL | TRAIL_SL
    price: float                  # close price (PARTIAL_CLOSE) or new SL (MOVE/TRAIL)
    fraction: float = 0.0         # PARTIAL_CLOSE: fraction of current lot to close
    reason: str = ""


@dataclass(frozen=True)
class ManagedPosition:
    """Normalized view over an MT5 ``Position`` / paper dict / backtest position.

    Carries the minimal state that makes management *idempotent*: ``tp1_done`` /
    ``be_done`` record what has already happened so re-running the planner on the
    same bar never double-acts.
    """
    direction: str                # "BUY" | "SELL"
    entry: float                  # average entry price
    sl: float                     # current stop-loss price
    lot: float                    # current (remaining) lot size
    tp1: float                    # TP1 target (caller resolves: min(1:1 R, nearest pivot))
    tp1_done: bool = False        # TP1 partial already booked?
    be_done: bool = False         # stop already moved to break-even?


@dataclass(frozen=True)
class MarketCtx:
    """Market snapshot for the management decision."""
    price: float                            # current price (last M1 / bar close)
    atr: float = 0.0                        # ATR (price units) for the trailing buffer
    last_swing_high: Optional[float] = None  # most recent protected swing high
    last_swing_low: Optional[float] = None   # most recent protected swing low


@dataclass(frozen=True)
class AddVerdict:
    """Result of the pyramiding guard for a *new* order."""
    allowed: bool                 # may this order be placed at all?
    is_add: bool                  # is it an add (2nd+ position) vs the first?
    risk_factor: float            # multiply base risk by this when sizing
    n_open: int                   # open-position count seen
    reason: str


def _norm_dir(direction) -> str:
    d = (direction or "").upper().strip()
    if d in ("BUY", "LONG", "B"):
        return "BUY"
    if d in ("SELL", "SHORT", "S"):
        return "SELL"
    return d


def _reached(direction: str, price: float, level: float) -> bool:
    """Has ``price`` reached the favourable ``level`` for the position direction?"""
    return price >= level if direction == "BUY" else price <= level


def _tighter(direction: str, candidate: float, current: float) -> bool:
    """Is ``candidate`` a strictly more-protective stop than ``current``?
    For BUY a higher stop is tighter; for SELL a lower stop is tighter."""
    return candidate > current if direction == "BUY" else candidate < current


def plan_management(position: ManagedPosition, market: MarketCtx, *,
                    tp1_close_fraction: Optional[float] = None,
                    move_to_be: Optional[bool] = None,
                    be_offset: Optional[float] = None,
                    trail_enabled: Optional[bool] = None,
                    trail_atr_mult: Optional[float] = None) -> list[ManagementAction]:
    """Return the ordered, idempotent management plan for one open position.

    Rules (textbook — Risk & Trade Management + the SMC playbooks):

      1. **TP1 partial** — when price reaches ``position.tp1`` and TP1 hasn't been
         booked, close ``tp1_close_fraction`` of the current lot (banks profit;
         makes the runner risk-free).
      2. **Stop-to-break-even** — once TP1 is booked, move the stop to entry
         (+/- ``be_offset``), but only if that *tightens* the stop.
      3. **Swing-trailing** — after break-even, trail the stop behind the latest
         protected swing (under the higher-low for longs / over the lower-high
         for shorts), leaving a ``trail_atr_mult x ATR`` buffer beyond the wick.
         Monotonic: only ever tightens, and never to the wrong side of price.

    Idempotent: gated on ``position.tp1_done`` / ``be_done`` and the monotonic
    tighten check, so calling it repeatedly on the same bar is safe. Returns an
    empty list when there is nothing to do.
    """
    tp1_close_fraction = tp1_close_fraction if tp1_close_fraction is not None else DEFAULTS.tp1_close_fraction
    move_to_be = move_to_be if move_to_be is not None else DEFAULTS.move_to_be
    be_offset = be_offset if be_offset is not None else DEFAULTS.be_offset
    trail_enabled = trail_enabled if trail_enabled is not None else DEFAULTS.trail_enabled
    trail_atr_mult = trail_atr_mult if trail_atr_mult is not None else DEFAULTS.trail_atr_mult

    d = _norm_dir(position.direction)
    actions: list[ManagementAction] = []

    # ── Rule 1: TP1 partial close ────────────────────────────────────────────
    tp1_reached = _reached(d, market.price, position.tp1)
    tp1_booked_now = False
    if (not position.tp1_done and tp1_close_fraction > 0.0
            and position.lot > 0.0 and tp1_reached):
        actions.append(ManagementAction(
            kind=PARTIAL_CLOSE, price=float(position.tp1), fraction=float(tp1_close_fraction),
            reason=f"TP1 hit @ {position.tp1:g} - bank {tp1_close_fraction:.0%}, runner risk-free",
        ))
        tp1_booked_now = True

    # The TP1 milestone is sticky: once the partial is booked OR break-even has
    # been set (be_done), the runner stays "post-TP1" even if price later retraces
    # below TP1. tp1_reached covers the zero-fraction case (BE/trail with no
    # partial) and the bar TP1 is first touched.
    tp1_complete = position.tp1_done or position.be_done or tp1_booked_now or tp1_reached

    # ── Rule 2: stop-to-break-even (only after TP1, only if it tightens) ──────
    moved_be_now = False
    if move_to_be and tp1_complete and not position.be_done:
        be_price = position.entry + be_offset if d == "BUY" else position.entry - be_offset
        if _tighter(d, be_price, position.sl):
            actions.append(ManagementAction(
                kind=MOVE_SL, price=round(be_price, 6),
                reason="TP1 booked - stop to break-even",
            ))
            moved_be_now = True

    # ── Rule 3: swing-trailing ───────────────────────────────────────────────
    # Active once TP1 is complete AND the break-even step has settled (already
    # done, or BE disabled) — never on the same bar BE is first set, so the two
    # stop moves can't collide.
    be_settled = position.be_done or not move_to_be
    if trail_enabled and tp1_complete and be_settled and not moved_be_now:
        cand: Optional[float] = None
        if d == "BUY" and market.last_swing_low is not None:
            c = float(market.last_swing_low) - trail_atr_mult * float(market.atr)
            cand = c if c < market.price else None      # never trail above price
        elif d == "SELL" and market.last_swing_high is not None:
            c = float(market.last_swing_high) + trail_atr_mult * float(market.atr)
            cand = c if c > market.price else None       # never trail below price
        if cand is not None and _tighter(d, cand, position.sl):
            actions.append(ManagementAction(
                kind=TRAIL_SL, price=round(cand, 6),
                reason=f"trail behind protected swing (buffer {trail_atr_mult:g}xATR)",
            ))

    return actions


def classify_entry(n_open: int, *,
                   max_concurrent_positions: Optional[int] = None,
                   pyramid_add_risk_factor: Optional[float] = None) -> AddVerdict:
    """Pyramiding guard for a *new* order, given the current open-position count.

      * ``n_open == 0``        -> first position, full risk (``risk_factor = 1.0``).
      * ``1 <= n_open < cap``  -> an add; size at ``pyramid_add_risk_factor`` x base.
      * ``n_open >= cap``      -> blocked (``allowed = False``).

    The cap is the existing ``Settings.max_concurrent_positions`` — a single
    source of truth, no separate pyramiding cap.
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
