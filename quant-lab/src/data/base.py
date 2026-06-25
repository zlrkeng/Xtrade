"""DataAdapter contract + canonical OHLCV schema — the source-agnostic seam.

Every adapter returns a frame whose schema RIGIDLY matches the Production MT5
data contract (``xtrade/engineering/datasource.py`` / ``mt5_client.py``):

    columns = (time, open, high, low, close, tick_volume)

with ``time`` a tz-naive ``datetime64`` *column* (NOT the index, mirroring
``mt5_client``'s ``pd.to_datetime(df["time"], unit="s")`` + ``reset_index``),
rows sorted oldest→newest, duplicate timestamps dropped, and a clean
``RangeIndex``. OHLC are ``float64``; ``tick_volume`` is ``int64``.

This single, enforced contract is what lets OpenBB/yfinance data and live MT5
CSVs flow through the identical downstream pipeline with zero live-vs-sim drift.
"""
from __future__ import annotations

from typing import Optional, Protocol, runtime_checkable

import pandas as pd

# Canonical column order — mirrors the documented MT5 DataSource contract.
OHLCV_COLUMNS: tuple[str, ...] = (
    "time", "open", "high", "low", "close", "tick_volume",
)

_FLOAT_COLS: tuple[str, ...] = ("open", "high", "low", "close")


@runtime_checkable
class DataAdapter(Protocol):
    """Read-only OHLCV feed. One adapter per source; identical output schema.

    Mirrors the philosophy of the production ``DataSource`` Protocol: callers
    depend only on this interface, so swapping OpenBB→MT5 needs zero downstream
    change.
    """

    #: Short label for logs/telemetry (e.g. "OPENBB", "MT5CSV").
    name: str

    def get_ohlcv(self, symbol: str, start, end,
                  timeframe: str = "D1") -> Optional[pd.DataFrame]:
        """Canonical OHLCV frame for ``symbol`` between ``start`` and ``end``.

        ``start``/``end`` accept ``str`` ("2023-01-01") or ``datetime``.
        Returns ``None`` when no data is available (matching production).
        """
        ...


def build_ohlcv(*, time, open, high, low, close, tick_volume) -> pd.DataFrame:
    """Assemble array-likes into the canonical contract frame.

    The SINGLE construction point shared by every adapter, so output is
    byte-identical regardless of source. Coerces dtypes, strips tz, sorts,
    de-dupes on ``time``, and resets the index.
    """
    df = pd.DataFrame({
        "time": pd.to_datetime(pd.Series(time).reset_index(drop=True)),
        "open": pd.to_numeric(pd.Series(open).reset_index(drop=True), errors="coerce"),
        "high": pd.to_numeric(pd.Series(high).reset_index(drop=True), errors="coerce"),
        "low": pd.to_numeric(pd.Series(low).reset_index(drop=True), errors="coerce"),
        "close": pd.to_numeric(pd.Series(close).reset_index(drop=True), errors="coerce"),
        "tick_volume": pd.to_numeric(
            pd.Series(tick_volume).reset_index(drop=True), errors="coerce"),
    })
    # tz-naive to match MT5 (broker-time, tz-naive).
    if getattr(df["time"].dt, "tz", None) is not None:
        df["time"] = df["time"].dt.tz_localize(None)
    df["tick_volume"] = df["tick_volume"].fillna(0).astype("int64")
    for c in _FLOAT_COLS:
        df[c] = df[c].astype("float64")
    df = df[list(OHLCV_COLUMNS)]
    df = df.dropna(subset=["time"]).drop_duplicates("time")
    return df.sort_values("time").reset_index(drop=True)


def validate_ohlcv(df: Optional[pd.DataFrame]) -> pd.DataFrame:
    """Assert a frame matches the contract; return it unchanged. Raise on drift.

    The enforcement gate — call it at every adapter boundary so a schema
    regression fails loudly instead of silently corrupting a backtest.
    """
    if df is None:
        raise ValueError("OHLCV frame is None")
    cols = tuple(df.columns)
    if cols != OHLCV_COLUMNS:
        raise ValueError(f"column drift: {cols} != {OHLCV_COLUMNS}")
    if not pd.api.types.is_datetime64_any_dtype(df["time"]):
        raise ValueError("`time` must be datetime64")
    if getattr(df["time"].dt, "tz", None) is not None:
        raise ValueError("`time` must be tz-naive (MT5 broker-time)")
    for c in _FLOAT_COLS:
        if not pd.api.types.is_float_dtype(df[c]):
            raise ValueError(f"`{c}` must be float64, got {df[c].dtype}")
    if not pd.api.types.is_integer_dtype(df["tick_volume"]):
        raise ValueError(f"`tick_volume` must be integer, got {df['tick_volume'].dtype}")
    if not df["time"].is_monotonic_increasing:
        raise ValueError("`time` not sorted oldest→newest")
    if df["time"].duplicated().any():
        raise ValueError("duplicate timestamps in `time`")
    return df
