"""Broker-agnostic market-data abstraction — the "single source of truth" seam.

Phase 3, Thrust 1. Every analytical consumer (the six-phase pipeline, the
backtester, the dashboard) used to call :mod:`xtrade.engineering.mt5_client`
functions directly, hard-wiring the whole stack to MetaTrader 5 — and to MT5's
*integer* timeframe constants. This module inserts one seam between "where the
bars come from" and "what we compute on them"::

    DataSource (Protocol)          ← what every caller depends on
        └── MT5DataSource          ← the only adapter in this milestone

A second adapter (e.g. a future ``HyperliquidDataSource``) can be dropped in
with ZERO changes to any caller, because callers only ever touch the Protocol.
Nothing broker-specific leaks past this file: the Protocol speaks *string*
timeframes ("M1", "H4", "D1", …) and pandas DataFrames, never
``mt5.TIMEFRAME_*`` constants.

Design notes
------------
* **Import-clean.** Importing this module does NOT import ``MetaTrader5``, so
  the pipeline and tests can depend on ``DataSource`` with no broker installed.
  The MT5 import is lazy — paid only when an :class:`MT5DataSource` is actually
  constructed. (Mirrors how ``ui.auth`` lazy-imports streamlit and
  ``engineering.health`` lazy-imports MetaTrader5.)
* **Data only.** A DataSource *reads* OHLCV. Order *execution* stays in
  ``engineering.execution`` behind the existing ``BrokerCallable`` seam — read
  and write are deliberately separate abstractions.
* **Zero math drift.** :class:`MT5DataSource` is a thin pass-through to the
  existing ``mt5_client`` functions; the bars it returns are identical to what
  the pipeline fetched before this refactor.

DataFrame contract
------------------
Every fetch returns a pandas DataFrame with at least
``time, open, high, low, close, tick_volume`` (MT5's native shape), sorted
oldest→newest, or ``None`` when no data is available.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional, Protocol, runtime_checkable

import pandas as pd


# Canonical timeframe vocabulary spoken across the whole system. Adapters map
# these to their venue's native representation. Mirrors mt5_client.TF_MAP keys.
SUPPORTED_TIMEFRAMES: tuple[str, ...] = (
    "M1", "M5", "M15", "M30", "H1", "H2", "H4", "D1", "W1", "MN1",
)


@runtime_checkable
class DataSource(Protocol):
    """Read-only market-data feed. One adapter per venue.

    Every method takes a plain ``symbol`` string and (where relevant) a string
    ``timeframe`` drawn from :data:`SUPPORTED_TIMEFRAMES`. Implementations
    return pandas DataFrames (or ``None`` when unavailable) so every downstream
    analytic is identical regardless of venue.
    """

    #: Short human label for logs / telemetry (e.g. "MT5").
    name: str

    def ensure_connection(self) -> bool:
        """Idempotently connect/reconnect. Return True if the feed is reachable."""
        ...

    def get_ohlcv(self, symbol: str, timeframe: str,
                  bars: int) -> Optional[pd.DataFrame]:
        """Most-recent ``bars`` candles for ``symbol`` at ``timeframe``."""
        ...

    def get_daily_ohlcv(self, symbol: str,
                        days: int = 400) -> Optional[pd.DataFrame]:
        """Most-recent ``days`` daily candles."""
        ...

    def get_weekly_ohlcv(self, symbol: str,
                         weeks: int = 60) -> Optional[pd.DataFrame]:
        """Most-recent ``weeks`` weekly candles."""
        ...

    def get_monthly_ohlcv(self, symbol: str,
                          months: int = 36) -> Optional[pd.DataFrame]:
        """Most-recent ``months`` monthly candles."""
        ...

    def get_ohlcv_range(self, symbol: str, timeframe: str,
                        from_date: datetime,
                        to_date: datetime) -> Optional[pd.DataFrame]:
        """OHLCV between two UTC datetimes (inclusive of in-window bar opens)."""
        ...


class MT5DataSource:
    """MetaTrader 5 adapter — the only data source in this milestone.

    A thin wrapper over :mod:`xtrade.engineering.mt5_client`. It adds exactly
    one responsibility: translating the canonical *string* timeframe into MT5's
    integer constant, so no caller ever imports ``MetaTrader5``. The MT5 module
    is imported lazily at construction, keeping :mod:`datasource` import-clean
    for non-MT5 environments.
    """

    name = "MT5"

    def __init__(self) -> None:
        # Lazy import: only an actual MT5 data source needs the broker module.
        from xtrade.engineering import mt5_client
        self._c = mt5_client
        self._tf_map = mt5_client.TF_MAP

    def _tf(self, timeframe: str):
        """Map a canonical string timeframe → MT5 integer constant."""
        tf = self._tf_map.get(timeframe)
        if tf is None:
            raise ValueError(f"Unknown timeframe: {timeframe}")
        return tf

    def ensure_connection(self) -> bool:
        return self._c.ensure_mt5()

    def get_ohlcv(self, symbol: str, timeframe: str,
                  bars: int) -> Optional[pd.DataFrame]:
        return self._c.get_ohlcv(symbol, self._tf(timeframe), bars)

    def get_daily_ohlcv(self, symbol: str,
                        days: int = 400) -> Optional[pd.DataFrame]:
        return self._c.get_daily_ohlcv(symbol, days)

    def get_weekly_ohlcv(self, symbol: str,
                         weeks: int = 60) -> Optional[pd.DataFrame]:
        return self._c.get_weekly_ohlcv(symbol, weeks)

    def get_monthly_ohlcv(self, symbol: str,
                          months: int = 36) -> Optional[pd.DataFrame]:
        return self._c.get_monthly_ohlcv(symbol, months)

    def get_ohlcv_range(self, symbol: str, timeframe: str,
                        from_date: datetime,
                        to_date: datetime) -> Optional[pd.DataFrame]:
        return self._c.get_ohlcv_range(symbol, self._tf(timeframe),
                                       from_date, to_date)


# ─── Default source (process-wide singleton) ─────────────────────────────────

_DEFAULT_SOURCE: Optional[DataSource] = None


def get_default_source() -> DataSource:
    """Return the process-wide default DataSource (MT5), constructed once.

    Existing callers that don't pass an explicit ``source`` keep MT5 behavior
    unchanged. Tests and future multi-asset callers pass their own source.
    """
    global _DEFAULT_SOURCE
    if _DEFAULT_SOURCE is None:
        _DEFAULT_SOURCE = MT5DataSource()
    return _DEFAULT_SOURCE


def set_default_source(source: Optional[DataSource]) -> None:
    """Override (or reset, with ``None``) the default source. Mainly for tests."""
    global _DEFAULT_SOURCE
    _DEFAULT_SOURCE = source


# ─── Snapshot replay (Phase 3, Step 2 — parity tooling) ──────────────────────

class SnapshotDataSource:
    """Replays OHLCV frames captured from a live feed (see ``tools/capture_snapshot``).

    A :class:`DataSource` over *frozen* data: it lets :func:`xtrade.quant.analysis.analyze`
    and the pipeline run deterministically on the exact bars a dashboard saw at
    one instant — the basis for on-demand parity checks (``tools/parity_check``),
    offline replay, and promoting a live capture to a golden fixture. No broker,
    no network; pure pandas, so it stays import-clean.

    ``snapshot`` is the dict written by ``capture_snapshot``: frames keyed by
    ``frames[symbol][timeframe]`` (lists of OHLCV records).
    """

    name = "SNAPSHOT"

    def __init__(self, snapshot: dict):
        self._frames: dict = {}
        for sym, tfs in (snapshot.get("frames") or {}).items():
            self._frames[sym] = {}
            for tf, records in (tfs or {}).items():
                if records is None:
                    continue
                df = pd.DataFrame(records)
                if "time" in df.columns:
                    df["time"] = pd.to_datetime(df["time"])
                self._frames[sym][tf] = df.reset_index(drop=True)
        self.meta: dict = snapshot.get("meta", {})

    @classmethod
    def from_file(cls, path) -> "SnapshotDataSource":
        import json
        with open(path, "r", encoding="utf-8") as f:
            return cls(json.load(f))

    def ensure_connection(self) -> bool:
        return True

    def _get(self, symbol: str, tf: str):
        return (self._frames.get(symbol) or {}).get(tf)

    def get_ohlcv(self, symbol, timeframe, bars):
        df = self._get(symbol, timeframe)
        return None if df is None else df.tail(bars).reset_index(drop=True)

    def get_daily_ohlcv(self, symbol, days=400):
        df = self._get(symbol, "D1")
        return None if df is None else df.tail(days).reset_index(drop=True)

    def get_weekly_ohlcv(self, symbol, weeks=60):
        df = self._get(symbol, "W1")
        return None if df is None else df.tail(weeks).reset_index(drop=True)

    def get_monthly_ohlcv(self, symbol, months=36):
        df = self._get(symbol, "MN1")
        return None if df is None else df.tail(months).reset_index(drop=True)

    def get_ohlcv_range(self, symbol, timeframe, from_date, to_date):
        df = self._get(symbol, timeframe)
        if df is None or "time" not in df.columns:
            return None
        lo, hi = pd.to_datetime(from_date), pd.to_datetime(to_date)
        return df[(df["time"] >= lo) & (df["time"] <= hi)].reset_index(drop=True)
