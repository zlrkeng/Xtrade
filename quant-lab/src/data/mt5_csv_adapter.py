"""MT5CsvAdapter — reads live MT5 historical CSVs into the canonical contract.

The seam that eliminates live-vs-sim drift. A CSV produced by dumping a frame
from the production ``MT5DataSource`` (columns ``time, open, high, low, close,
tick_volume`` [+ optional ``spread, real_volume``]) round-trips back to a
byte-identical canonical frame. As a convenience it also accepts MT5's
"Export" headers (``<DATE> <TIME> <OPEN> ... <TICKVOL>``), combining the split
date/time columns.

This is the planned drop-in for when live MT5 history replaces yfinance; the
fetch path (selecting the right CSV per symbol/timeframe) stays intentionally
thin until that data exists.
"""
from __future__ import annotations

import os
from typing import Optional

import pandas as pd

from typing import List

from .base import build_ohlcv, validate_ohlcv
from .market_data import MarketData, align_ohlcv_fields

# Source header (lower-cased, angle-brackets stripped) → canonical name.
_ALIASES = {
    "datetime": "time",
    "tickvol": "tick_volume", "tick_vol": "tick_volume",
    "realvol": "real_volume", "real_vol": "real_volume",
}


class MT5CsvAdapter:
    """OHLCV from on-disk MT5 CSVs. Satisfies the ``DataAdapter`` contract."""

    name = "MT5CSV"

    def __init__(self, csv_dir: str = "data/mt5") -> None:
        self.csv_dir = csv_dir

    # ── public API ──────────────────────────────────────────────────────────
    def get_ohlcv(self, symbol: str, start=None, end=None,
                  timeframe: str = "D1") -> Optional[pd.DataFrame]:
        path = self._resolve(symbol, timeframe)
        if not os.path.exists(path):
            return None
        df = self._normalize(pd.read_csv(path))
        if start is not None:
            df = df[df["time"] >= pd.to_datetime(start)]
        if end is not None:
            df = df[df["time"] <= pd.to_datetime(end)]
        df = df.reset_index(drop=True)
        return validate_ohlcv(df) if len(df) else None

    def get_panel(self, symbols: List[str], start=None, end=None,
                  timeframe: str = "D1") -> MarketData:
        """Multi-asset MarketData from per-symbol MT5 CSVs (live-shaped data).

        Uses the SAME ``align_ohlcv_fields`` as the research adapter, so a live
        MT5 export produces an identical panel to yfinance — zero research↔live
        drift for the cross-sectional engine.
        """
        cols = ("open", "high", "low", "close", "volume")
        fields: dict = {f: {} for f in cols}
        for s in symbols:
            df = self.get_ohlcv(s, start, end, timeframe)
            if df is None:
                raise FileNotFoundError(
                    f"no MT5 CSV for {s} ({timeframe}) in {self.csv_dir}")
            idx = pd.DatetimeIndex(df["time"])
            for f in ("open", "high", "low", "close"):
                fields[f][s] = pd.Series(df[f].to_numpy(), index=idx)
            fields["volume"][s] = pd.Series(df["tick_volume"].to_numpy(), index=idx)
        frames = {f: pd.DataFrame(fields[f]) for f in cols}
        return align_ohlcv_fields(frames, symbols)

    def read_csv(self, path: str) -> Optional[pd.DataFrame]:
        """Normalize an explicit CSV path (used by tests / ad-hoc replay)."""
        if not os.path.exists(path):
            return None
        df = self._normalize(pd.read_csv(path))
        return validate_ohlcv(df) if len(df) else None

    # ── internals ───────────────────────────────────────────────────────────
    def _resolve(self, symbol: str, timeframe: str) -> str:
        return os.path.join(self.csv_dir, f"{symbol}_{timeframe}.csv")

    @staticmethod
    def _normalize(raw: pd.DataFrame) -> pd.DataFrame:
        df = raw.copy()
        df.columns = [str(c).strip().lower().lstrip("<").rstrip(">").strip()
                      for c in df.columns]
        df = df.rename(columns=_ALIASES)

        # Derive the `time` series. MT5 "Export" splits DATE and TIME columns;
        # a production-frame dump has a single full-datetime `time`.
        if "time" in df.columns and "date" in df.columns:
            combined = (df["date"].astype(str).str.strip() + " "
                        + df["time"].astype(str).str.strip())
            time_series = pd.to_datetime(combined, errors="coerce")
        elif "time" in df.columns:
            time_series = pd.to_datetime(df["time"], errors="coerce")
        elif "date" in df.columns:
            time_series = pd.to_datetime(df["date"], errors="coerce")
        else:
            raise ValueError("MT5 CSV has no `time`/`date` column")

        vol_col = next(
            (c for c in ("tick_volume", "volume", "vol") if c in df.columns), None)
        return build_ohlcv(
            time=time_series,
            open=df["open"], high=df["high"], low=df["low"], close=df["close"],
            tick_volume=df[vol_col] if vol_col else 0,
        )
