"""Range-based volatility estimators (Baltas–Kosowski 2013).

The **Yang–Zhang (2000)** estimator: the most efficient daily-OHLC range vol —
drift-independent, handles overnight gaps, and (per the digest) the lowest-turnover
choice for vol-targeting TSMOM. Pure numpy/pandas (lean mandate). Uses the full
OHLC we already carry in the canonical data contract.

YZ variance = overnight var + k·(open-close var) + (1-k)·Rogers–Satchell var,
  k = 0.34 / (1.34 + (n+1)/(n-1)).
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def yang_zhang(open_: pd.Series, high: pd.Series, low: pd.Series,
               close: pd.Series, window: int = 21,
               ann_factor: int = 252) -> pd.Series:
    """Rolling Yang–Zhang volatility, annualized. Index-aligned to ``close``."""
    o = np.log(open_ / close.shift(1))   # overnight (close-to-open) log return
    u = np.log(high / open_)             # high vs open
    d = np.log(low / open_)              # low  vs open
    c = np.log(close / open_)            # open-to-close log return

    n = window
    k = 0.34 / (1.34 + (n + 1) / (n - 1))

    var_overnight = o.rolling(n).var()                    # ddof=1
    var_openclose = c.rolling(n).var()
    rs = u * (u - c) + d * (d - c)                        # Rogers–Satchell per bar
    var_rs = rs.rolling(n).mean()

    var_yz = var_overnight + k * var_openclose + (1.0 - k) * var_rs
    vol = np.sqrt(var_yz.clip(lower=0.0) * ann_factor)
    return pd.Series(vol, index=close.index, name="yang_zhang_vol")
