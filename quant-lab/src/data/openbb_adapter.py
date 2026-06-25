"""OpenBBAdapter — Steps 1-2 ingestion (OpenBB core, yfinance provider).

Normalizes OpenBB's yfinance equity history into the canonical OHLCV contract
(see :mod:`src.data.base`) and snapshots every pull to ``data/snapshots/`` so
backtests are deterministic (yfinance silently revises history) — mirroring the
production ``SnapshotDataSource``.

Fetch path — IMPORTANT
----------------------
The blueprint's high-level call ``obb.equity.price.historical(..., provider=
"yfinance")`` requires OpenBB's ``equity`` *router* to build its static package,
which references provider models (e.g. ``OBBject_EquityInfo``) that only exist
when providers beyond yfinance are installed. Our **strictly-lean** install
(openbb-core + openbb-equity + openbb-yfinance) therefore cannot build the
router.

To honor BOTH the lean footprint and "OpenBB/yfinance source", this adapter
calls OpenBB's yfinance **provider fetcher** directly
(``YFinanceEquityHistoricalFetcher``) — identical provider code & data, no
router build needed. Set ``use_router=True`` to use the high-level
``obb.equity.price.historical`` call instead (only works in a fuller install).
Either way the output schema is identical, behind the ``DataAdapter`` seam.
"""
from __future__ import annotations

import os
from typing import Optional

import pandas as pd

from .base import build_ohlcv, validate_ohlcv

# Canonical timeframe → yfinance/OpenBB interval string.
_TF_TO_INTERVAL = {
    "M1": "1m", "M5": "5m", "M15": "15m", "M30": "30m",
    "H1": "1h", "D1": "1d", "W1": "1W", "MN1": "1M",
}


def _run_async(coro_factory):
    """Run an async coroutine whether or not an event loop is already running.

    Plain scripts: ``asyncio.run``. Inside Jupyter (which owns the loop),
    ``asyncio.run`` would raise — so we execute in a worker thread with its own
    loop. Keeps ``OpenBBAdapter`` usable from notebooks AND CLIs.
    """
    import asyncio
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro_factory())
    import concurrent.futures
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
        return ex.submit(lambda: asyncio.run(coro_factory())).result()


class OpenBBAdapter:
    """OHLCV via OpenBB. ``name`` and ``get_ohlcv`` satisfy ``DataAdapter``."""

    name = "OPENBB"

    def __init__(self, provider: str = "yfinance",
                 snapshot_dir: str = "data/snapshots",
                 use_snapshot: bool = True,
                 use_router: bool = False) -> None:
        self.provider = provider
        self.snapshot_dir = snapshot_dir
        self.use_snapshot = use_snapshot
        self.use_router = use_router  # high-level obb.* call (needs fuller install)

    # ── public API ──────────────────────────────────────────────────────────
    def get_ohlcv(self, symbol: str, start, end,
                  timeframe: str = "D1") -> Optional[pd.DataFrame]:
        path = self._snapshot_path(symbol, timeframe, start, end)
        if self.use_snapshot and os.path.exists(path):
            return validate_ohlcv(pd.read_csv(path, parse_dates=["time"]))

        raw = self._fetch(symbol, start, end, timeframe)
        if raw is None or len(raw) == 0:
            return None
        df = validate_ohlcv(self._normalize(raw))
        self._write_snapshot(df, path)
        return df

    # ── fetch ───────────────────────────────────────────────────────────────
    def _fetch(self, symbol: str, start, end, timeframe: str) -> Optional[pd.DataFrame]:
        interval = _TF_TO_INTERVAL.get(timeframe, "1d")
        if self.use_router:
            from openbb import obb  # lazy: triggers router static build
            res = obb.equity.price.historical(
                symbol=symbol, start_date=str(start), end_date=str(end),
                provider=self.provider, interval=interval,
            )
            return res.to_dataframe()
        return self._fetch_via_provider(symbol, start, end, interval)

    @staticmethod
    def _fetch_via_provider(symbol: str, start, end, interval: str) -> Optional[pd.DataFrame]:
        # Lean path: OpenBB yfinance provider fetcher, no router/static build.
        from openbb_yfinance.models.equity_historical import (
            YFinanceEquityHistoricalFetcher,
        )
        params = {
            "symbol": symbol, "start_date": str(start),
            "end_date": str(end), "interval": interval,
        }
        rows = _run_async(lambda: YFinanceEquityHistoricalFetcher.fetch_data(params, {}))
        if not rows:
            return None
        records = [r.model_dump() if hasattr(r, "model_dump") else dict(r)
                   for r in rows]
        return pd.DataFrame.from_records(records)

    # ── normalize / snapshot ────────────────────────────────────────────────
    @staticmethod
    def _normalize(raw: pd.DataFrame) -> pd.DataFrame:
        # Result carries a 'date' column (or DatetimeIndex) + lower-case OHLC +
        # 'volume' (plus dividend/split_ratio/vwap we ignore).
        df = raw.reset_index()
        time_col = next(
            (c for c in ("date", "datetime", "time", "index") if c in df.columns),
            None,
        )
        if time_col is None:
            time_col = next(
                (c for c in df.columns
                 if pd.api.types.is_datetime64_any_dtype(df[c])), None)
        if time_col is None:
            raise ValueError("OpenBB result has no datetime column to map to `time`")

        vol_col = next((c for c in ("volume", "tick_volume") if c in df.columns), None)
        return build_ohlcv(
            time=df[time_col],
            open=df["open"], high=df["high"], low=df["low"], close=df["close"],
            tick_volume=df[vol_col] if vol_col else 0,
        )

    def _snapshot_path(self, symbol: str, timeframe: str, start, end) -> str:
        fn = f"{symbol}_{self.provider}_{timeframe}_{start}_{end}.csv"
        fn = fn.replace(":", "").replace(" ", "")
        return os.path.join(self.snapshot_dir, fn)

    @staticmethod
    def _write_snapshot(df: pd.DataFrame, path: str) -> None:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        df.to_csv(path, index=False)
