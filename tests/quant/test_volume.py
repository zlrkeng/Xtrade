"""Golden-value tests for xtrade.quant.volume."""
import sys

import pandas as pd

from tests._helpers import TestRunner, load_expected, load_ohlcv
from xtrade.quant.volume import analyze_volume_v2, calc_volume_all, calc_vrvp


def _vrvp_payload(v):
    return {
        "n_bins": len(v.get("bins", [])),
        "poc": v.get("poc"),
        "poc_vol": v.get("poc_vol"),
        "va_high": v.get("va_high"),
        "va_low": v.get("va_low"),
        "n_hvn": len(v.get("hvn", [])),
        "n_lvn": len(v.get("lvn", [])),
        "total_vol": v.get("total_vol"),
    }


def _last_row_payload(df):
    last = df.iloc[-1]
    def _safe_float(v):
        try:
            f = float(v)
            return None if f != f else f
        except Exception:
            return None
    return {
        "cum_delta": _safe_float(last.get("cum_delta")),
        "obv": _safe_float(last.get("obv")),
        "obv_ema": _safe_float(last.get("obv_ema")),
        "vol_ratio": _safe_float(last.get("vol_ratio")),
        "vol_spike": bool(last.get("vol_spike", False)),
        "mfi": _safe_float(last.get("mfi")),
        "cmf": _safe_float(last.get("cmf")),
        "delta_momentum": _safe_float(last.get("delta_momentum")),
        "streak": int(last.get("streak", 0)),
        "exhaustion": int(last.get("exhaustion", 0)),
    }


def main():
    r = TestRunner("volume")
    df_h4 = load_ohlcv("h4")
    expected = load_expected("volume")

    vrvp = calc_vrvp(df_h4, bins=24)
    r.case("calc_vrvp", got=_vrvp_payload(vrvp), expected=expected["calc_vrvp"])

    df_vol = calc_volume_all(df_h4)
    r.case("calc_volume_all (last row)", got=_last_row_payload(df_vol),
           expected=expected["calc_volume_all_last_row"])

    av = analyze_volume_v2(df_vol, mfi_overbought=80, mfi_oversold=20)
    av_payload = {k: v for k, v in av.items() if k not in ("scores", "signals")}
    r.case("analyze_volume_v2", got=av_payload, expected=expected["analyze_volume_v2"])

    # Regression test for the uint64 underflow bug: when MT5 hands us uint64
    # tick_volume on red-dominant bars, (bull_vol - bear_vol) used to wrap
    # to ~1.8e+19. Confirm calc_volume_all now casts internally so the
    # last bar's delta_momentum stays in a sane order of magnitude.
    import numpy as np
    df_u64 = df_h4.copy()
    df_u64["tick_volume"] = df_u64["tick_volume"].astype("uint64")
    df_u64_vol = calc_volume_all(df_u64)
    last_dm = df_u64_vol["delta_momentum"].iloc[-1]
    # The int64 version's delta_momentum is the source of truth (the bug
    # produced values >> 1e+15 in magnitude; healthy values are usually <
    # the daily tick_volume sum, easily under 1e+8 for typical broker data).
    r.case("calc_volume_all handles uint64 tick_volume (no underflow)",
           condition=abs(float(last_dm)) < 1e+12,
           )

    return r.finish()


if __name__ == "__main__":
    sys.exit(main())
