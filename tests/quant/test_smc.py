"""Golden-value tests for xtrade.quant.smc."""
import sys

from tests._helpers import TestRunner, load_expected, load_ohlcv
from xtrade.quant.indicators import calc_mr_ms, calc_pivot
from xtrade.quant.smc import (
    build_stable_fib_table, calc_fib_touch_prob, calc_fib_zones,
    detect_market_structure, detect_trend, find_impulse_move, find_structure_swings,
)


def _trim_swings(swings):
    return [{"idx": s["idx"], "price": s["price"], "label": s.get("label")}
            for s in swings[-4:]]


def main():
    r = TestRunner("smc")
    df_h4 = load_ohlcv("h4")
    df_d = load_ohlcv("d")
    df_w = load_ohlcv("w")
    expected = load_expected("smc")

    f_highs, f_lows, direction, sh, sl = find_structure_swings(df_h4, lookback=200, fractal_n=5)
    swings_payload = {
        "direction": direction,
        "swing_high": sh,
        "swing_low": sl,
        "n_highs": len(f_highs),
        "n_lows": len(f_lows),
        "last_4_highs": _trim_swings(f_highs),
        "last_4_lows": _trim_swings(f_lows),
    }
    r.case("find_structure_swings", got=swings_payload,
           expected=expected["find_structure_swings"])

    imp_h, imp_l, valid = find_impulse_move(f_highs, f_lows, direction)
    r.case("find_impulse_move",
           got={"impulse_high": imp_h, "impulse_low": imp_l, "valid": valid},
           expected=expected["find_impulse_move"])

    fib_ret, fib_ext = calc_fib_zones(imp_h, imp_l, direction)
    fib_payload = {
        "n_retrace": len(fib_ret),
        "n_extensions": len(fib_ext),
        "golden_zone_prices": [z["price"] for z in fib_ret if z.get("zone_name") == "GOLDEN"],
    }
    r.case("calc_fib_zones", got=fib_payload, expected=expected["calc_fib_zones"])

    ms = detect_market_structure(df_h4, n=20)
    ms_payload = {
        "trend": ms["trend"], "pattern": ms["pattern"],
        "bos_count": ms["bos_count"], "bos_dir": ms["bos_dir"],
        "choch": ms["choch"], "phase": ms["phase"],
        "strength": ms["strength"],
    }
    r.case("detect_market_structure", got=ms_payload,
           expected=expected["detect_market_structure"])

    trend, pattern = detect_trend(df_h4, n=20)
    r.case("detect_trend", got={"trend": trend, "pattern": pattern},
           expected=expected["detect_trend"])

    # NEW cases
    fib_touch = calc_fib_touch_prob(df_d, fib_ret, direction, sh, sl,
                                       lookback=250, adr_cv=1.0, adr_base=5)
    r.case("calc_fib_touch_prob", got=fib_touch,
           expected=expected["calc_fib_touch_prob"])

    d_piv = calc_pivot(df_d.iloc[-2])
    mr_ms = calc_mr_ms(d_piv)
    merged, swing_info = build_stable_fib_table(df_d, df_w, df_d, d_piv, mr_ms,
                                                  lookback=250, adr_cv=1.0,
                                                  adr_base=5, cz_thr=6.0)
    top3 = merged[:3] if merged else []
    fib_table_payload = {
        "n_merged": len(merged),
        "trend_align": swing_info.get("trend_align"),
        "d1_dir": swing_info.get("d1", {}).get("dir"),
        "w1_dir": swing_info.get("w1", {}).get("dir"),
        "top_3": [{
            "label": z.get("label"),
            "price": z.get("price"),
            "stars": z.get("stars"),
            "type": z.get("type"),
        } for z in top3],
    }
    r.case("build_stable_fib_table", got=fib_table_payload,
           expected=expected["build_stable_fib_table"])

    return r.finish()


if __name__ == "__main__":
    sys.exit(main())
