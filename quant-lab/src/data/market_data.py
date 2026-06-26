"""MarketData — aligned multi-asset OHLCV panel (the cross-sectional data seam).

Per-field 2-D frames (rows = time, cols = assets), all sharing one DatetimeIndex.
Supports positional row-slicing for walk-forward folds, so the robust optimizer
can drive it exactly like the single-asset frame.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List

import pandas as pd


def align_ohlcv_fields(fields: "dict[str, pd.DataFrame]",
                       symbols: List[str]) -> "MarketData":
    """Align ragged per-field frames (time × symbol) into a MarketData.

    Shared by every multi-asset adapter (yfinance, MT5 CSV) so research and live
    data are aligned identically: start at the latest first-date (all assets
    live), end at the earliest last-date; reindex to the UNION of trading days
    and forward-fill each asset across its holidays. Volume NaNs → 0.
    """
    close = fields["close"]
    missing = [s for s in symbols if close[s].first_valid_index() is None]
    if missing:
        raise ValueError(f"align_ohlcv_fields: no price data for {missing}")
    first = max(close[s].first_valid_index() for s in symbols)
    last = min(close[s].last_valid_index() for s in symbols)
    idx = pd.DatetimeIndex(close.loc[first:last].index)
    out: dict = {}
    for fkey, fr in fields.items():
        fr = fr.loc[first:last].reindex(idx).ffill()
        fr.index = idx
        out[fkey] = fr
    out["volume"] = out["volume"].fillna(0.0)
    return MarketData(time=idx, open=out["open"], high=out["high"], low=out["low"],
                      close=out["close"], volume=out["volume"], symbols=list(symbols))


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
