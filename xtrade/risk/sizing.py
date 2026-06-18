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
                  contract_size=100.0, usd_factor=1.0, min_lot=0.01,
                  risk_factor=1.0):
    """Fixed-fractional lot size from entry, stop-loss, account balance, and risk %.

    ``contract_size`` is units per 1.0 lot — 100 for gold (the default, which
    keeps every existing caller byte-identical), 100_000 for FX majors, 1 for
    crypto/indices. It must match the broker's PnL contract for the risk to be
    targeted correctly *and* for the 0.01-min-lot floor to bind in real units
    (the small-account capital-floor depends on this being per-asset).

    ``usd_factor`` converts the per-unit P/L from the quote currency to USD —
    1.0 for USD-quoted instruments (default; backward-compatible), ``1/price``
    for JPY-quoted pairs. Without it a USDJPY position is mis-sized because its
    quote-currency (JPY) risk isn't converted to the USD account.

    ``risk_factor`` scales the per-trade risk budget — 1.0 = full risk (default,
    backward-compatible), 0.5 for a half-risk pyramiding add. Supplied by
    ``risk.trade_manager.classify_entry`` so 2nd/3rd concurrent entries risk less."""
    account_balance = account_balance if account_balance is not None else DEFAULTS.account_balance
    risk_percent = risk_percent if risk_percent is not None else DEFAULTS.risk_percent

    risk_usd = account_balance * risk_percent * float(risk_factor) / 100
    sl_dist = abs(entry - sl)
    if sl_dist == 0:
        return min_lot
    denom = sl_dist * float(contract_size) * float(usd_factor)
    if denom == 0:
        return min_lot
    return max(min_lot, min(round(risk_usd / denom, 2), 10.0))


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
    closed_trades: Optional[Iterable[dict]] = None,
    consecutive_loss_threshold: int = 2,
    reduction_factor: float = 0.5,
    floor_fraction: float = 0.25,
    strategy_filter: Optional[str] = None,
    contract_size: float = 100.0,
    usd_factor: float = 1.0,
    min_lot: float = 0.01,
    risk_factor: float = 1.0,
):
    """Drawdown-adjusted lot size.

    Computes the standard fixed-fractional lot, then reduces it
    multiplicatively for each consecutive loss past the threshold,
    never below ``floor_fraction`` of the base lot.

    ``risk_factor`` (forwarded to ``lot_size_calc``) scales the base risk before
    the streak reduction — 0.5 for a half-risk pyramiding add. The two effects
    compound: a half-risk add taken inside a losing streak is reduced on top.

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
    base = lot_size_calc(entry, sl,
                          account_balance=account_balance,
                          risk_percent=risk_percent,
                          contract_size=contract_size,
                          usd_factor=usd_factor,
                          min_lot=min_lot,
                          risk_factor=risk_factor)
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
