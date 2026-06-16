"""Risk team — position sizing.

Fixed-fractional lot calculation: lot = (balance * risk%) / (stop_distance * 100).
Caps at [0.01, 10.0] lots. Defaults pulled from xtrade.config.DEFAULTS;
the dashboard passes sidebar-mutated values explicitly.

Also exposes ``count_consecutive_losses`` and ``asymmetric_lot_size`` for
drawdown-adjusted sizing: after N back-to-back losses we cut the lot
size in half (or to a configurable floor fraction); a single win restores
full size. The ATLAS/Matrix signal detectors are unaware of this layer.
"""
from __future__ import annotations

from typing import Iterable, Optional

from xtrade.config import DEFAULTS


def lot_size_calc(entry, sl, *, account_balance=None, risk_percent=None,
                  contract_size=None, min_lot=None):
    """Fixed-fractional lot size from entry, stop-loss, account balance, and risk %.

    ``contract_size`` and ``min_lot`` default to the broker-verified GOLDm#
    spec in ``DEFAULTS`` (1.0 oz/lot, 0.1 min). Pass them explicitly for other
    instruments. lot = risk_usd / (stop_distance × contract_size), clamped to
    ``[min_lot, 10.0]``.
    """
    account_balance = account_balance if account_balance is not None else DEFAULTS.account_balance
    risk_percent = risk_percent if risk_percent is not None else DEFAULTS.risk_percent
    contract_size = contract_size if contract_size is not None else DEFAULTS.contract_size
    min_lot = min_lot if min_lot is not None else DEFAULTS.broker_min_lot

    risk_usd = account_balance * risk_percent / 100
    sl_dist = abs(entry - sl)
    if sl_dist == 0:
        return min_lot
    return max(min_lot, min(round(risk_usd / (sl_dist * contract_size), 2), 10.0))


def count_consecutive_losses(closed_trades: Iterable[dict],
                              *, strategy_filter: Optional[str] = None) -> int:
    """Count the trailing consecutive-loss streak in ``closed_trades``.

    ``closed_trades`` must be iterable of trade-log records with a
    ``profit`` field. Records are walked newest-first; a positive or
    zero ``profit`` ends the streak. ``strategy_filter`` scopes to one
    tagged strategy.
    """
    trades = list(closed_trades)
    if strategy_filter is not None:
        trades = [t for t in trades if t.get("strategy", "default") == strategy_filter]
    streak = 0
    for t in reversed(trades):
        if "profit" not in t:
            continue
        p = float(t["profit"])
        if p < 0:
            streak += 1
        else:
            break
    return streak


def asymmetric_lot_size(
    entry,
    sl,
    *,
    account_balance=None,
    risk_percent=None,
    contract_size=None,
    min_lot=None,
    closed_trades: Optional[Iterable[dict]] = None,
    consecutive_loss_threshold: int = 2,
    reduction_factor: float = 0.5,
    floor_fraction: float = 0.25,
    strategy_filter: Optional[str] = None,
):
    """Drawdown-adjusted lot size.

    Computes the standard fixed-fractional lot, then reduces it
    multiplicatively for each consecutive loss past the threshold,
    never below ``floor_fraction`` of the base lot.

    Effective scale =
        1.0                                  if streak <  threshold
        reduction_factor ** (streak - thr + 1)  if streak >= threshold
        clipped at floor_fraction.

    Examples (threshold=2, reduction_factor=0.5, floor_fraction=0.25):
        streak 0 -> 1.00x   (full)
        streak 1 -> 1.00x   (still full — threshold not crossed)
        streak 2 -> 0.50x   (cut in half)
        streak 3 -> 0.25x   (floor)
        streak 4 -> 0.25x   (clamped at floor)
    """
    min_lot = min_lot if min_lot is not None else DEFAULTS.broker_min_lot
    base = lot_size_calc(entry, sl,
                          account_balance=account_balance,
                          risk_percent=risk_percent,
                          contract_size=contract_size,
                          min_lot=min_lot)
    streak = count_consecutive_losses(closed_trades or [],
                                       strategy_filter=strategy_filter)

    if streak < consecutive_loss_threshold:
        scale = 1.0
    else:
        steps = streak - consecutive_loss_threshold + 1
        scale = max(floor_fraction, reduction_factor ** steps)

    sized = max(min_lot, round(base * scale, 2))
    return sized, {
        "base_lot": base,
        "streak": streak,
        "scale": round(scale, 3),
        "reduced": scale < 1.0,
    }
