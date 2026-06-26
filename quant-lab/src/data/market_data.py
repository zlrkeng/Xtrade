"""MarketData — aligned multi-asset OHLCV panel (the cross-sectional data seam).

Per-field 2-D frames (rows = time, cols = assets), all sharing one DatetimeIndex.
Supports positional row-slicing for walk-forward folds, so the robust optimizer
can drive it exactly like the single-asset frame.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List

import pandas as pd


@dataclass
class MarketData:
    time: pd.DatetimeIndex
    open: pd.DataFrame
    high: pd.DataFrame
    low: pd.DataFrame
    close: pd.DataFrame
    volume: pd.DataFrame
    symbols: List[str]

    def __len__(self) -> int:
        return len(self.time)

    @property
    def n_assets(self) -> int:
        return len(self.symbols)

    def slice(self, a: int, b: int) -> "MarketData":
        """Positional row slice [a:b] across every field (walk-forward folds)."""
        sl = slice(a, b)
        return MarketData(
            time=self.time[sl],
            open=self.open.iloc[sl], high=self.high.iloc[sl],
            low=self.low.iloc[sl], close=self.close.iloc[sl],
            volume=self.volume.iloc[sl], symbols=list(self.symbols),
        )
