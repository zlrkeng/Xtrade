"""Golden-value tests for xtrade.quant.indicators against fixture data.

If any test fails, either:
  (a) a refactor changed the math unintentionally → fix the code, OR
  (b) the change was intentional → regenerate fixtures with
      ``python -m tests.fixtures._generate``.
"""
import sys

from tests._helpers import TestRunner, load_expected, load_ohlcv
from xtrade.quant.indicators import (
    calc_adr, calc_atr_wilder, calc_developing_pivot, calc_ma_system, calc_mr_ms,
    calc_pivot, calc_reach, calc_rw, calc_rw_status, calc_stochastic, calc_vr,
    calc_vwap, calc_vwap_direction, get_vwap_zone, get_winter_levels,
)


def _ma_payload(ms):
    return {
        "alignment": ms.get("alignment"),
        "ma_signal": ms.get("ma_signal"),
        "ma_bull_pct": ms.get("ma_bull_pct"),
        "cross_type": ms.get("cross_type"),
        "ribbon_strength": ms.get("ribbon_strength"),
        "ribbon_width": ms.get("ribbon_width"),
        "ribbon_pct": ms.get("ribbon_pct"),
        "bull_count": ms.get("bull_count"),
        "bear_count": ms.get("bear_count"),
        "above_ema50": ms.get("above_ema50"),
        "above_ema200": ms.get("above_ema200"),
        "above_sma200": ms.get("above_sma200"),
        "ema_values": {str(p): ms["emas"][p]["value"]
                       for p in [9, 21, 50, 200] if p in ms.get("emas", {})},
        "sma_values": {str(p): ms["smas"][p]["value"]
                       for p in [20, 50, 100, 200] if p in ms.get("smas", {})},
        "nearest_support_name": ms["nearest_support"][0] if ms.get("nearest_support") else None,
        "nearest_resist_name":  ms["nearest_resist"][0]  if ms.get("nearest_resist")  else None,
    }


def main():
    r = TestRunner("indicators")
    df_h4 = load_ohlcv("h4")
    df_d = load_ohlcv("d")
    df_w = load_ohlcv("w")
    df_m = load_ohlcv("m")
    expected = load_expected("indicators")

    yest = df_d.iloc[-2]

    piv = calc_pivot(yest)
    r.case("calc_pivot", got=piv, expected=expected["calc_pivot"])

    mr_ms = calc_mr_ms(piv)
    r.case("calc_mr_ms", got=mr_ms, expected=expected["calc_mr_ms"])

    adr, adr_pctile = calc_adr(df_d, 5)
    r.case("calc_adr", got={"adr": adr, "pctile": adr_pctile},
           expected=expected["calc_adr"])

    atr_h4, _ = calc_atr_wilder(df_h4, 14)
    r.case("calc_atr_wilder(H4)", got=atr_h4, expected=expected["calc_atr_wilder_h4"])

    atr_d, _ = calc_atr_wilder(df_d, 14)
    r.case("calc_atr_wilder(D1)", got=atr_d, expected=expected["calc_atr_wilder_d1"])

    cl_pct, ur_pct, lr_pct = calc_reach(df_d, adr)
    r.case("calc_reach",
           got={"cl_pct": cl_pct, "ur_pct": ur_pct, "lr_pct": lr_pct},
           expected=expected["calc_reach"])

    stoch = calc_stochastic(df_h4)
    r.case("calc_stochastic", got=stoch, expected=expected["calc_stochastic"])

    vwap_v, vwap_delta, b1u, b1d, b2u, b2d = calc_vwap(df_h4)
    r.case("calc_vwap",
           got={"v": vwap_v, "delta": vwap_delta, "b1u": b1u, "b1d": b1d, "b2u": b2u, "b2d": b2d},
           expected=expected["calc_vwap"])

    vr = calc_vr(df_d, adr)
    r.case("calc_vr", got=vr, expected=expected["calc_vr"])

    rw = calc_rw(df_d, 250)
    r.case("calc_rw", got=rw, expected=expected["calc_rw"])

    # NEW cases
    dev_piv, delta_p = calc_developing_pivot(df_d)
    r.case("calc_developing_pivot",
           got={"dev_piv": dev_piv, "delta_p": delta_p},
           expected=expected["calc_developing_pivot"])

    winter = get_winter_levels(df_d, df_w, df_m)
    r.case("get_winter_levels", got=winter, expected=expected["get_winter_levels"])

    ma_system = calc_ma_system(df_h4)
    r.case("calc_ma_system", got=_ma_payload(ma_system),
           expected=expected["calc_ma_system"])

    zone = get_vwap_zone(vwap_v, piv, mr_ms)
    r.case("get_vwap_zone", got=zone, expected=expected["get_vwap_zone"])

    vwap_dir, vwap_dir_delta = calc_vwap_direction(df_h4, n=5)
    r.case("calc_vwap_direction",
           got={"direction": vwap_dir, "delta": vwap_dir_delta},
           expected=expected["calc_vwap_direction"])

    rw_status = calc_rw_status(vr)
    r.case("calc_rw_status", got=rw_status, expected=expected["calc_rw_status"])

    return r.finish()


if __name__ == "__main__":
    sys.exit(main())
