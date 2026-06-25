"""TA-Lib indicator wrappers — Step 3 (reusable, Series-in / Series-out).

Thin wrappers that keep the pandas index intact (TA-Lib speaks raw float64
numpy) and centralize the reference parameters so strategies never call TA-Lib
directly. Reference set for ``kama_bbands_v1``:

  * Bollinger Bands %b  -> ``bb_percent_b``  (timeperiod=10, nbdev=5)
  * KAMA fast           (timeperiod=5)
  * KAMA slow           (timeperiod=24)

NaN warmup is preserved (TA-Lib emits NaN until each indicator is seeded);
downstream signal logic treats NaN as "no signal".
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import talib


def _arr(close: pd.Series) -> np.ndarray:
    """Contiguous float64 array as TA-Lib requires."""
    return np.ascontiguousarray(close.to_numpy(dtype=np.float64))


def kama(close: pd.Series, timeperiod: int = 30) -> pd.Series:
    """Kaufman Adaptive Moving Average, index-aligned to ``close``."""
    out = talib.KAMA(_arr(close), timeperiod=timeperiod)
    return pd.Series(out, index=close.index, name=f"kama_{timeperiod}")


def bbands(close: pd.Series, timeperiod: int = 10, nbdev: float = 5.0,
           matype: int = 0) -> pd.DataFrame:
    """Bollinger Bands (upper/middle/lower), index-aligned."""
    upper, middle, lower = talib.BBANDS(
        _arr(close), timeperiod=timeperiod,
        nbdevup=nbdev, nbdevdn=nbdev, matype=matype,
    )
    return pd.DataFrame(
        {"bb_upper": upper, "bb_middle": middle, "bb_lower": lower},
        index=close.index,
    )


def bbands_percent_b(close: pd.Series, timeperiod: int = 10, nbdev: float = 5.0,
                     matype: int = 0) -> pd.Series:
    """Bollinger %b = (close - lower) / (upper - lower). NaN where bands degenerate."""
    bands = bbands(close, timeperiod=timeperiod, nbdev=nbdev, matype=matype)
    width = bands["bb_upper"] - bands["bb_lower"]
    pb = (close - bands["bb_lower"]) / width.replace(0.0, np.nan)
    return pd.Series(pb, index=close.index, name="bb_percent_b")


def stddev(close: pd.Series, timeperiod: int = 10, nbdev: float = 1.0) -> pd.Series:
    """Rolling standard deviation (TA-Lib STDDEV). Basis for the P5 dynamic stop."""
    out = talib.STDDEV(_arr(close), timeperiod=timeperiod, nbdev=nbdev)
    return pd.Series(out, index=close.index, name="stddev")


def efficiency_ratio(close: pd.Series, window: int = 10) -> pd.Series:
    """Kaufman Efficiency Ratio in [0,1]: ~1 = clean trend, ~0 = choppy/range.

    ER = |net change over window| / sum(|bar-to-bar change|). The regime gate for
    the turning-point hedge (KAMA's own internal trend-cleanliness measure).
    """
    change = (close - close.shift(window)).abs()
    vol = close.diff().abs().rolling(window).sum()
    er = change / vol.replace(0.0, np.nan)
    return pd.Series(er, index=close.index, name="efficiency_ratio")
