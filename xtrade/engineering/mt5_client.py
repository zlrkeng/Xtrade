"""MetaTrader 5 client.

The single owner of `import MetaTrader5`. Owns broker connectivity, OHLCV
ingestion, multi-timeframe fetchers, and the timeframe string-to-constant map.

Streamlit caching decorators live in the dashboard wrappers (legacy_main.py
for now, xtrade/app.py after Stage 5), not here, so this module stays
import-clean for tests and non-UI callers.

Replaces v26 lines 73-125 and 3305-3313. The module-level `mt5.initialize()`
side effect at v26 line 70 is replaced by lazy idempotent init inside
`ensure_mt5`; every fetcher calls it first.
"""
from __future__ import annotations

import MetaTrader5 as mt5
import pandas as pd


TF_MAP = {
    "M1": mt5.TIMEFRAME_M1,
    "M5": mt5.TIMEFRAME_M5,
    "M15": mt5.TIMEFRAME_M15,
    "M30": mt5.TIMEFRAME_M30,
    "H1": mt5.TIMEFRAME_H1,
    "H2": mt5.TIMEFRAME_H2,
    "H4": mt5.TIMEFRAME_H4,
    "D1": mt5.TIMEFRAME_D1,
    "W1": mt5.TIMEFRAME_W1,
    "MN1": mt5.TIMEFRAME_MN1,
}


def ensure_mt5() -> bool:
    """Idempotent broker init / reconnect. Returns True if MT5 is reachable."""
    try:
        info = mt5.terminal_info()
        if info is None:
            mt5.initialize()
            return mt5.terminal_info() is not None
        return True
    except Exception:
        try:
            mt5.initialize()
            return True
        except Exception:
            return False


def get_ohlcv(symbol, tf, bars):
    ensure_mt5()
    rates = mt5.copy_rates_from_pos(symbol, tf, 0, bars)
    if rates is None or len(rates) == 0:
        return None
    df = pd.DataFrame(rates)
    df["time"] = pd.to_datetime(df["time"], unit="s")
    df.drop_duplicates("time", inplace=True)
    return df.reset_index(drop=True)


def get_daily_ohlcv(symbol, days=400):
    """Daily OHLC."""
    ensure_mt5()
    rates = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_D1, 0, days)
    if rates is None or len(rates) < 30:
        return None
    df = pd.DataFrame(rates)
    df["time"] = pd.to_datetime(df["time"], unit="s")
    return df.reset_index(drop=True)


def get_weekly_ohlcv(symbol, weeks=60):
    ensure_mt5()
    rates = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_W1, 0, weeks)
    if rates is None or len(rates) < 5:
        return None
    df = pd.DataFrame(rates)
    df["time"] = pd.to_datetime(df["time"], unit="s")
    return df.reset_index(drop=True)


def get_monthly_ohlcv(symbol, months=36):
    ensure_mt5()
    rates = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_MN1, 0, months)
    if rates is None or len(rates) < 3:
        return None
    df = pd.DataFrame(rates)
    df["time"] = pd.to_datetime(df["time"], unit="s")
    return df.reset_index(drop=True)


def get_tf_data(symbol, tf_name="M1", bars=100):
    ensure_mt5()
    tf = TF_MAP.get(tf_name, mt5.TIMEFRAME_M1)
    rates = mt5.copy_rates_from_pos(symbol, tf, 0, bars)
    if rates is None or len(rates) < 10:
        return None
    df = pd.DataFrame(rates)
    df["time"] = pd.to_datetime(df["time"], unit="s")
    return df


# ─── Date-range fetchers (Stage 7+ crash-replay) ──────────────────────────────

def get_ohlcv_range(symbol, tf, from_date, to_date):
    """Fetch OHLCV between two datetime bounds (UTC). Returns None if nothing.

    Uses MT5's copy_rates_range. `from_date` and `to_date` are inclusive of
    the bar OPEN times that fall in the window. The broker decides how far
    back history goes; if `from_date` predates the available data, the call
    returns whatever's available from that side.
    """
    ensure_mt5()
    rates = mt5.copy_rates_range(symbol, tf, from_date, to_date)
    if rates is None or len(rates) == 0:
        return None
    df = pd.DataFrame(rates)
    df["time"] = pd.to_datetime(df["time"], unit="s")
    df.drop_duplicates("time", inplace=True)
    return df.reset_index(drop=True)


def get_daily_ohlcv_range(symbol, from_date, to_date):
    """Daily OHLC between two date bounds."""
    return get_ohlcv_range(symbol, mt5.TIMEFRAME_D1, from_date, to_date)
