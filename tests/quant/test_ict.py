"""Golden-value tests for xtrade.quant.ict."""
import sys

from tests._helpers import TestRunner, load_expected, load_ohlcv
from xtrade.quant.indicators import calc_adr, calc_mr_ms, calc_pivot
from xtrade.quant.ict import (
    ict_detect_demand_supply, ict_detect_fvg, ict_detect_liquidity_levels,
    ict_detect_ob, ict_find_confluence, ict_scan_all,
)
from xtrade.quant.smc import detect_market_structure


def main():
    r = TestRunner("ict")
    df_h4 = load_ohlcv("h4")
    df_d = load_ohlcv("d")
    expected = load_expected("ict")

    ms_h4 = detect_market_structure(df_h4, n=20)

    fvg = ict_detect_fvg(df_h4, scan_bars=50)
    r.case("ict_detect_fvg",
           got={
               "n": len(fvg),
               "n_bull": sum(1 for f in fvg if f.get("dir") == "BULL"),
               "n_bear": sum(1 for f in fvg if f.get("dir") == "BEAR"),
               "n_filled": sum(1 for f in fvg if f.get("filled")),
               "nearest_dist": fvg[0]["dist"] if fvg else None,
           },
           expected=expected["ict_detect_fvg"])

    ob = ict_detect_ob(df_h4, scan_bars=40)
    r.case("ict_detect_ob",
           got={
               "n": len(ob),
               "n_bull": sum(1 for f in ob if f.get("dir") == "BULL"),
               "n_bear": sum(1 for f in ob if f.get("dir") == "BEAR"),
               "n_mitigated": sum(1 for f in ob if f.get("mitigated")),
           },
           expected=expected["ict_detect_ob"])

    ds = ict_detect_demand_supply(df_h4, ms_h4, scan_bars=50)
    r.case("ict_detect_demand_supply",
           got={
               "n": len(ds),
               "n_demand": sum(1 for f in ds if f.get("type") == "DEMAND"),
               "n_supply": sum(1 for f in ds if f.get("type") == "SUPPLY"),
           },
           expected=expected["ict_detect_demand_supply"])

    yest = df_d.iloc[-2]
    d_piv = calc_pivot(yest)
    mr_ms = calc_mr_ms(d_piv)
    confluenced = ict_find_confluence(list(fvg) + list(ob), d_piv, mr_ms, [], threshold=15)
    r.case("ict_find_confluence",
           got={
               "n_zones": len(confluenced),
               "total_conf_matches": sum(len(z.get("confluence", [])) for z in confluenced),
           },
           expected=expected["ict_find_confluence"])

    liquidity = ict_detect_liquidity_levels(df_h4, ms_h4, scan_bars=80)
    r.case("ict_detect_liquidity_levels",
           got={
               "n_bsl": len(liquidity["bsl"]), "n_ssl": len(liquidity["ssl"]),
               "n_eqh": len(liquidity["eqh"]), "n_eql": len(liquidity["eql"]),
           },
           expected=expected["ict_detect_liquidity_levels"])

    adr, _ = calc_adr(df_d, 5)
    curr_price = round(float(df_h4["close"].iloc[-1]), 2)
    scan = ict_scan_all(df_h4, df_d, ms_h4, d_piv, mr_ms, [], curr_price, adr)
    r.case("ict_scan_all",
           got={
               "n_fvg": len(scan["fvg"]), "n_ifvg": len(scan["ifvg"]),
               "n_ob": len(scan["ob"]),
               "n_demand": len(scan["demand"]), "n_supply": len(scan["supply"]),
               "n_near": len(scan["all_near"]),
               "has_liquidity": "liquidity" in scan,
           },
           expected=expected["ict_scan_all"])

    return r.finish()


if __name__ == "__main__":
    sys.exit(main())
