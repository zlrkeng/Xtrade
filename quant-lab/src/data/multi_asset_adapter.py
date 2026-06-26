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

from .market_data import MarketData

# canonical symbol -> yfinance ticker
_DEFAULT_MAP: Dict[str, str] = {
    "XAUUSD": "GC=F",        # COMEX gold future (clean OHLC proxy for spot)
    "EURUSD": "EURUSD=X",
    "GBPUSD": "GBPUSD=X",
    "USDJPY": "USDJPY=X",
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
        import yfinance as yf
        tickers = [self.symbol_map[s] for s in symbols]
        raw = yf.download(tickers, start=str(start), end=str(end),
                          progress=False, auto_adjust=True, group_by="column")
        inv = {self.symbol_map[s]: s for s in symbols}

        frames: Dict[str, pd.DataFrame] = {}
        for fkey, fcol in _FIELDS.items():
            sub = raw[fcol].rename(columns=inv)[symbols]   # time x canonical-symbol
            frames[fkey] = sub

        # alignment: all-live window, union index, forward-fill holidays
        close = frames["close"]
        first = max(close[s].first_valid_index() for s in symbols)
        last = min(close[s].last_valid_index() for s in symbols)
        idx = pd.DatetimeIndex(close.loc[first:last].index)

        out = {}
        for fkey, fr in frames.items():
            fr = fr.loc[first:last].reindex(idx).ffill()
            fr.index = idx
            out[fkey] = fr
        out["volume"] = out["volume"].fillna(0.0)

        return MarketData(time=idx, open=out["open"], high=out["high"],
                          low=out["low"], close=out["close"],
                          volume=out["volume"], symbols=list(symbols))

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
