"""BacktestConfig — Step 5 money-management & cost knobs.

Maps the blueprint's risk parameters onto ``vbt.Portfolio.from_signals`` inputs.
Transaction costs (``fees`` = commission, ``slippage``) are first-class fields
(requirement 4.2) and default to ZERO so the golden-number parity run is clean
before realism is layered on.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class BacktestConfig:
    # ── money management (Step 5) ──
    init_cash: float = 5000.0
    size: float = 0.50            # 50% of cash per entry (SizeType.Percent)
    direction: str = "longonly"

    # ── dynamic risk ──
    sl_atr_mult: float = 3.0      # stop = sl_atr_mult * stddev / price  (fraction)
    sl_trail: bool = True         # trailing stop-loss
    tp_stop: float = 0.40         # 40% take-profit

    # ── transaction-cost realism seams (default OFF for parity) ──
    fees: float = 0.0             # commission as a fraction of order value
    slippage: float = 0.0         # slippage as a fraction

    # ── annualization basis only (does NOT affect end value / total return) ──
    freq: str = "1D"

    @classmethod
    def zero_cost(cls, **kw) -> "BacktestConfig":
        """Explicit zero-cost config for the parity gate."""
        return cls(fees=0.0, slippage=0.0, **kw)

    @classmethod
    def with_costs(cls, fees: float, slippage: float, **kw) -> "BacktestConfig":
        """Realism config — spread/commission layered on."""
        return cls(fees=fees, slippage=slippage, **kw)
