"""Golden-value tests for xtrade.quant.probability."""
import sys

from tests._helpers import TestRunner, load_expected, load_ohlcv
from xtrade.quant.indicators import calc_adr, calc_mr_ms, calc_pivot
from xtrade.quant.probability import (
    calc_level_probs, calc_live_probs, calc_matrix_probs, calc_matrix_steps,
    calc_nearest_pivot, calc_prob_accuracy, calc_prob_hl, calc_step_count,
    calc_step_from_touch_probs, calc_step_probs, find_cz,
)


def main():
    r = TestRunner("probability")
    df_h4 = load_ohlcv("h4")
    df_d = load_ohlcv("d")
    df_w = load_ohlcv("w")
    df_m = load_ohlcv("m")
    expected = load_expected("probability")

    piv = calc_pivot(df_d.iloc[-2])
    mr_ms = calc_mr_ms(piv)
    adr, _ = calc_adr(df_d, 5)

    p_up, p_down, bias = calc_prob_hl(df_d, 250, adr)
    r.case("calc_prob_hl",
           got={"p_up": p_up, "p_down": p_down, "bias": bias},
           expected=expected["calc_prob_hl"])

    probs, counts, eligible, total = calc_level_probs(df_d, piv, mr_ms, 250, 1.0, 5)
    r.case("calc_level_probs",
           got={"probs": probs, "counts": counts, "eligible": eligible, "total": total},
           expected=expected["calc_level_probs"])

    steps = calc_step_probs(df_d, piv, 250, 1.0, 5)
    r.case("calc_step_probs", got=steps, expected=expected["calc_step_probs"])

    winter = {
        "D": calc_pivot(df_d.iloc[-2]),
        "W": calc_pivot(df_w.iloc[-2]),
        "M": calc_pivot(df_m.iloc[-2]),
    }
    cz = find_cz(winter, 6.0)
    r.case("find_cz", got=cz, expected=expected["find_cz"])

    # NEW cases
    accuracy = calc_prob_accuracy(probs, counts, eligible)
    accuracy_payload = {
        "winner": accuracy.get("winner"),
        "avg_up": accuracy.get("avg_up"),
        "avg_dn": accuracy.get("avg_dn"),
        "eligible": accuracy.get("eligible"),
        "n_threshold_rows": len(accuracy.get("threshold_table", [])),
        "n_win_levels": len(accuracy.get("win_levels", [])),
        "best_threshold_thr": (accuracy.get("best_threshold") or {}).get("thr"),
    }
    r.case("calc_prob_accuracy", got=accuracy_payload,
           expected=expected["calc_prob_accuracy"])

    step_from_touch = calc_step_from_touch_probs(probs)
    r.case("calc_step_from_touch_probs", got=step_from_touch,
           expected=expected["calc_step_from_touch_probs"])

    mx_probs, mx_counts, mx_eligible, mx_total = calc_matrix_probs(df_d, piv, mr_ms, 250)
    r.case("calc_matrix_probs",
           got={"probs": mx_probs, "counts": mx_counts,
                 "eligible": mx_eligible, "total": mx_total},
           expected=expected["calc_matrix_probs"])

    mx_steps = calc_matrix_steps(df_d, piv, 250)
    r.case("calc_matrix_steps", got=mx_steps, expected=expected["calc_matrix_steps"])

    curr_price = round(float(df_h4["close"].iloc[-1]), 2)
    yest_close = float(df_d.iloc[-2]["close"])
    u_step, d_step = calc_step_count(curr_price, piv, mr_ms, yest_close)
    r.case("calc_step_count",
           got={"u_step": u_step, "d_step": d_step,
                 "curr_price": curr_price, "yest_close": yest_close},
           expected=expected["calc_step_count"])

    nearest_name, nearest_dist = calc_nearest_pivot(curr_price, piv, mr_ms)
    r.case("calc_nearest_pivot",
           got={"name": nearest_name, "dist": nearest_dist},
           expected=expected["calc_nearest_pivot"])

    live_probs = calc_live_probs(curr_price, piv, mr_ms, probs, adr)
    r.case("calc_live_probs", got=live_probs, expected=expected["calc_live_probs"])

    return r.finish()


if __name__ == "__main__":
    sys.exit(main())
