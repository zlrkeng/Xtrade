"""Risk team — Stage 7 gap fill.

Two ceilings on intended new orders:

  1. Concurrent position count: refuse new entries when the broker already
     holds `max_concurrent_positions` open positions on the same symbol.

  2. Gross notional: rough USD-value cap across open positions + the incoming
     one. Estimated as `lot * current_price * contract_size` per position
     (GOLDm# is broker-verified at 1 oz/lot). Default cap is 10x
     `account_balance` (10x leverage).

Wired as a precondition into `xtrade.engineering.execution.execute_trade` and
called after the kill switch.
"""
from __future__ import annotations

from typing import Optional

from xtrade.config import DEFAULTS

# Avoid a circular import at module load: engineering.execution imports from
# risk.exposure (lazily). We import get_positions lazily inside check_exposure.


def check_exposure(intended_lot: float,
                    intended_price: float,
                    *,
                    symbol: Optional[str] = None,
                    max_concurrent_positions: Optional[int] = None,
                    max_gross_notional: Optional[float] = None,
                    account_balance: Optional[float] = None,
                    contract_size: float = 1.0,
                    ) -> tuple[bool, str]:
    """Return (allow, reason) for the intended new order.

    `intended_price` is used to estimate the new order's notional; in practice
    the dashboard / pipeline knows the current price. If you don't have one,
    pass the entry from the signal (close enough for a precondition check).

    `contract_size` defaults to 1.0 (GOLDm#: 1 oz per lot, broker-verified).
    Forex would be 100_000 — pass explicitly. Per-symbol values live in
    xtrade.symbols.contract_size.
    """
    symbol = symbol or DEFAULTS.symbol
    max_concurrent_positions = (max_concurrent_positions
                                if max_concurrent_positions is not None
                                else DEFAULTS.max_concurrent_positions)
    account_balance = account_balance if account_balance is not None else DEFAULTS.account_balance
    if max_gross_notional is None:
        max_gross_notional = account_balance * DEFAULTS.max_gross_notional_mult

    # Lazy import to avoid circular dependency with engineering.execution
    from xtrade.engineering.execution import get_positions

    try:
        positions = get_positions(symbol=symbol)
    except Exception:
        positions = []

    if len(positions) >= max_concurrent_positions:
        return False, (
            f"Max concurrent positions reached: {len(positions)} >= "
            f"{max_concurrent_positions} on {symbol}"
        )

    existing_notional = 0.0
    for p in positions:
        vol = float(getattr(p, "volume", 0.0))
        price = float(getattr(p, "price_open", intended_price))
        existing_notional += vol * price * contract_size

    incoming_notional = float(intended_lot) * float(intended_price) * contract_size
    total_notional = existing_notional + incoming_notional

    if total_notional > max_gross_notional:
        return False, (
            f"Gross notional cap reached: ${total_notional:,.0f} > "
            f"${max_gross_notional:,.0f} (existing ${existing_notional:,.0f} + "
            f"incoming ${incoming_notional:,.0f})"
        )

    return True, "OK"
