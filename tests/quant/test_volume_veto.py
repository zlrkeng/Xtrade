"""Tests for the volume-divergence veto."""
from __future__ import annotations

import sys

import pandas as pd

from tests._helpers import TestRunner
from xtrade.quant.volume_veto import volume_confirms


def _make_frame(*, cvd_sign: int, delta_mom: float, vol_ratio: float,
                divergence: int = 0, bars: int = 12) -> pd.DataFrame:
    """Hand-build a minimal calc_volume_all-shaped DataFrame for the veto.

    We don't run calc_volume_all here — we only need the columns the veto
    reads, sized over enough bars to clear the INSUFFICIENT_BARS guard.
    """
    rows = []
    bull = 1000 if cvd_sign > 0 else 0
    bear = 0 if cvd_sign > 0 else 1000
    for _ in range(bars):
        rows.append({
            "bull_vol": bull,
            "bear_vol": bear,
            "delta_momentum": delta_mom,
            "vol_ratio": vol_ratio,
            "vp_divergence": divergence,
        })
    return pd.DataFrame(rows)


def main() -> int:
    r = TestRunner("volume_veto")

    # WAIT signal -> always allow (nothing to confirm).
    res = volume_confirms(_make_frame(cvd_sign=0, delta_mom=0, vol_ratio=1.0),
                          "WAIT")
    r.case("WAIT signal always allowed", condition=res.allow)

    # BUY with positive CVD + delta + healthy tape -> allow.
    res = volume_confirms(_make_frame(cvd_sign=1, delta_mom=500, vol_ratio=1.4),
                          "BUY")
    r.case("BUY with aligned volume allowed",
           condition=(res.allow and res.score >= 70))

    # BUY with bearish divergence -> veto.
    res = volume_confirms(_make_frame(cvd_sign=1, delta_mom=500, vol_ratio=1.4,
                                       divergence=-1), "BUY")
    r.case("BUY with bearish divergence vetoed",
           condition=(not res.allow and "DIVERGENCE" in res.reason))

    # BUY with negative CVD + negative delta -> veto.
    res = volume_confirms(_make_frame(cvd_sign=-1, delta_mom=-500, vol_ratio=1.2),
                          "BUY")
    r.case("BUY without volume backing vetoed",
           condition=(not res.allow and "NO_VOLUME_BACKING" in res.reason))

    # Dead tape -> veto regardless of direction.
    res = volume_confirms(_make_frame(cvd_sign=1, delta_mom=300, vol_ratio=0.4),
                          "BUY")
    r.case("Dead tape (vol_ratio < 0.7) vetoed",
           condition=(not res.allow and "DEAD_TAPE" in res.reason))

    # SELL with negative CVD + negative delta -> allow.
    res = volume_confirms(_make_frame(cvd_sign=-1, delta_mom=-400, vol_ratio=1.3),
                          "SELL")
    r.case("SELL with aligned volume allowed",
           condition=(res.allow and res.score >= 70))

    # SELL with bullish divergence -> veto.
    res = volume_confirms(_make_frame(cvd_sign=-1, delta_mom=-400, vol_ratio=1.3,
                                       divergence=1), "SELL")
    r.case("SELL with bullish divergence vetoed",
           condition=(not res.allow and "DIVERGENCE" in res.reason))

    # Empty/short frame -> allow (fail-open; pipeline shouldn't crash early).
    short = pd.DataFrame([{"bull_vol": 0, "bear_vol": 0, "delta_momentum": 0,
                           "vol_ratio": 1.0, "vp_divergence": 0}])
    res = volume_confirms(short, "BUY")
    r.case("Insufficient bars -> fail-open allow",
           condition=(res.allow and res.reason == "INSUFFICIENT_BARS"))

    return r.finish()


if __name__ == "__main__":
    sys.exit(main())
