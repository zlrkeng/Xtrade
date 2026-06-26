"""MultiAssetAdapter — aligned, forward-filled multi-asset OHLCV panel.

Fetches a basket of canonical symbols (mapped to yfinance tickers; gold via the
reliable COMEX future GC=F, aliased XAUUSD) and returns a :class:`MarketData`.
Alignment policy (approved): start at the latest first-date across assets (all
live), end at the earliest last-date; reindex to the UNION of trading days and
**forward-fill** each asset across its holidays (flat bar at prior close while
other markets trade). Snapshots the panel for determinism.

Uses the `yfinance` library directly (our lean OpenBB install lacks the
currency/commodity routers); the live ``MT5CsvAdapter`` will supply native MT5
symbols later with the same MarketData contract.
"""
from __future__ import annotations

import os
from typing import Dict, List, Optional

import pandas as pd

from .market_data import MarketData, align_ohlcv_fields

# canonical symbol -> yfinance ticker (MT5-compatible macro universe)
_DEFAULT_MAP: Dict[str, str] = {
    "XAUUSD": "GC=F",        # COMEX gold future (clean OHLC proxy for spot)
    "XAGUSD": "SI=F",        # COMEX silver future
    "EURUSD": "EURUSD=X",
    "GBPUSD": "GBPUSD=X",
    "USDJPY": "USDJPY=X",
    "AUDUSD": "AUDUSD=X",
    "USDCAD": "USDCAD=X",
    "USDCHF": "USDCHF=X",
    "SPX": "^GSPC",          # S&P 500 index
    "NDX": "^NDX",           # Nasdaq-100 index
}
_FIELDS = {"open": "Open", "high": "High", "low": "Low",
           "close": "Close", "volume": "Volume"}


class MultiAssetAdapter:
    name = "MULTI_YF"

    def __init__(self, symbol_map: Optional[Dict[str, str]] = None,
                 snapshot_dir: str = "data/snapshots",
                 use_snapshot: bool = True) -> None:
        self.symbol_map = symbol_map or dict(_DEFAULT_MAP)
        self.snapshot_dir = snapshot_dir
        self.use_snapshot = use_snapshot

    # ── public API ──────────────────────────────────────────────────────────
    def get_panel(self, symbols: List[str], start, end) -> MarketData:
        path = self._snapshot_path(symbols, start, end)
        if self.use_snapshot and os.path.exists(path):
            return self._load_snapshot(path, symbols)
        md = self._fetch(symbols, start, end)
        self._write_snapshot(md, path)
        return md

    # ── fetch + align ───────────────────────────────────────────────────────
    def _fetch(self, symbols: List[str], start, end) -> MarketData:
        # Per-ticker fetch with retries — far more reliable than a batch download
        # (yfinance intermittently drops individual futures tickers in a batch).
        import time as _time
        import yfinance as yf

        data: Dict[str, dict] = {fkey: {} for fkey in _FIELDS}
        for s in symbols:
            tk = self.symbol_map[s]
            hist = None
            for _ in range(3):
                try:
                    h = yf.Ticker(tk).history(start=str(start), end=str(end),
                                              auto_adjust=True)
                    if h is not None and len(h):
                        hist = h
                        break
                except Exception:
                    pass
                _time.sleep(1.0)
            if hist is None or not len(hist):
                raise RuntimeError(f"yfinance: no data for {s} ({tk}) after retries")
            idx = pd.DatetimeIndex(hist.index)
            if idx.tz is not None:
                idx = idx.tz_localize(None)
            hist.index = idx
            for fkey, fcol in _FIELDS.items():
                data[fkey][s] = hist[fcol]

        frames = {fkey: pd.DataFrame(data[fkey]) for fkey in _FIELDS}
        return align_ohlcv_fields(frames, symbols)

    # ── snapshot (determinism) ──────────────────────────────────────────────
    def _snapshot_path(self, symbols, start, end) -> str:
        key = "-".join(symbols)
        fn = f"panel_{key}_{start}_{end}.csv".replace(":", "").replace(" ", "")
        return os.path.join(self.snapshot_dir, fn)

    @staticmethod
    def _write_snapshot(md: MarketData, path: str) -> None:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        wide = pd.concat(
            {f: getattr(md, f) for f in ("open", "high", "low", "close", "volume")},
            axis=1)
        wide.index.name = "time"
        wide.to_csv(path)

    @staticmethod
    def _load_snapshot(path: str, symbols: List[str]) -> MarketData:
        wide = pd.read_csv(path, header=[0, 1], index_col=0, parse_dates=True)
        idx = pd.DatetimeIndex(wide.index)
        get = lambda f: wide[f].reindex(columns=symbols)
        return MarketData(time=idx, open=get("open"), high=get("high"),
                          low=get("low"), close=get("close"),
                          volume=get("volume"), symbols=list(symbols))
