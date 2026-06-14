"""Golden-value tests for xtrade.quant.signals."""
import sys

from tests._helpers import TestRunner, load_expected, load_ohlcv
from xtrade.quant.indicators import calc_adr, calc_mr_ms, calc_pivot
from xtrade.quant.probability import calc_matrix_probs, calc_matrix_steps, calc_prob_hl
from xtrade.quant.signals import (
    build_scenario_plan, calc_anti_chase, calc_td_sequential, detect_market_mode,
    gen_one_line_summary, gen_quick_edge, generate_hint, get_chase_adaptive,
    get_context, map_confidence, scan_flow_setup, scan_sniper_setup, score_signal,
)
from xtrade.quant.smc import detect_market_structure


def _td_payload(td):
    return {k: v for k, v in td.items() if k != "bar_setup"}


def _setup_summary(s):
    if s is None: return None
    return {"ready": s.get("ready"), "status": s.get("status"),
            "passed": s.get("passed"), "bias": s.get("bias"), "rr": s.get("rr")}


def main():
    r = TestRunner("signals")
    df_h4 = load_ohlcv("h4")
    df_d = load_ohlcv("d")
    expected = load_expected("signals")

    piv = calc_pivot(df_d.iloc[-2])
    mr_ms = calc_mr_ms(piv)
    adr, _ = calc_adr(df_d, 5)
    p_up, p_down, _ = calc_prob_hl(df_d, 250, adr)
    ms = detect_market_structure(df_h4, n=20)

    sig, conf, bull, bear, rsi, _reasons = score_signal(df_h4, piv, mr_ms, ms["trend"], p_up)
    r.case("score_signal",
           got={"sig": sig, "conf": conf, "bull": bull, "bear": bear, "rsi": rsi},
           expected=expected["score_signal"])

    hint_action, _hint_text = generate_hint(sig, ms["trend"], p_up, p_down, conf,
                                              reach_live=0.0, gate_thr=50)
    r.case("generate_hint", got={"action": hint_action},
           expected=expected["generate_hint"])

    ctx = get_context(df_h4["close"].iloc[-1], piv, mr_ms, ms["trend"])
    r.case("get_context returns a non-empty string",
           condition=isinstance(ctx, str) and len(ctx) > 0)

    anti = calc_anti_chase(piv, 0.2)
    r.case("calc_anti_chase",
           got={"buf_r2": anti[0], "buf_s2": anti[1],
                 "delta_r2": anti[2], "delta_s2": anti[3]},
           expected=expected["calc_anti_chase"])

    # NEW cases
    m_probs, _, _, _ = calc_matrix_probs(df_d, piv, mr_ms, 250)
    m_steps = calc_matrix_steps(df_d, piv, 250)
    curr_price = round(float(df_h4["close"].iloc[-1]), 2)
    quick_lines, m1, m2 = gen_quick_edge(curr_price, piv, mr_ms, m_probs, m_steps)
    r.case("gen_quick_edge",
           got={"n_lines": len(quick_lines), "magnet1": m1, "magnet2": m2},
           expected=expected["gen_quick_edge"])

    summary = gen_one_line_summary(curr_price, piv, p_up, p_down,
                                       m_steps.get("up_r1r2", 0),
                                       m_steps.get("dn_s1s2", 0))
    r.case("gen_one_line_summary returns non-empty string",
           condition=isinstance(summary, str) and len(summary) > 0)
    # also pin the expected truthy
    r.case("gen_one_line_summary_truthy",
           got=bool(summary), expected=expected["gen_one_line_summary_truthy"])

    r.case("map_confidence",
           got={"high80": map_confidence(80), "med60": map_confidence(60),
                 "low30": map_confidence(30)},
           expected=expected["map_confidence"])

    chase_on, adaptive_on = get_chase_adaptive(50, 1.0)
    r.case("get_chase_adaptive",
           got={"chase_on": chase_on, "adaptive_on": adaptive_on},
           expected=expected["get_chase_adaptive"])

    td = calc_td_sequential(df_h4, compare_period=4)
    r.case("calc_td_sequential", got=_td_payload(td),
           expected=expected["calc_td_sequential"])

    # Synthetic-input cases (broker-independent, frozen)
    syn_ms = {"trend": "UP", "pattern": "HH/HL",
              "phase": "IMPULSE", "bos_count": 3, "bos_dir": "BULL",
              "strength": 75, "choch": False, "swing_highs": [], "swing_lows": []}
    mode = detect_market_mode(syn_ms, "NORMAL", "London", True, 55,
                                "UP", "HH/HL", curr_price, piv)
    r.case("detect_market_mode",
           got={
               "mode": mode["mode"], "total_score": mode["total_score"],
               "max_score": mode["max_score"], "bias": mode["bias"],
               "fib_zone": mode["fib_zone"], "scores": mode["scores"],
           },
           expected=expected["detect_market_mode"])

    syn_fib = [
        {"ratio": 0.618, "label": "61.8%", "price": curr_price - 5,
         "zone_high": curr_price - 4, "zone_low": curr_price - 6,
         "zone_name": "GOLDEN", "type": "Retrace", "stars": 3},
        {"ratio": 0.382, "label": "38.2%", "price": curr_price - 2,
         "zone_high": curr_price - 1, "zone_low": curr_price - 3,
         "zone_name": "SHALLOW", "type": "Retrace", "stars": 2},
    ]
    sniper = scan_sniper_setup(df_h4, syn_ms, syn_fib, {"all_near": []}, curr_price, atr_val=10.0)
    r.case("scan_sniper_setup", got=_setup_summary(sniper),
           expected=expected["scan_sniper_setup"])

    flow = scan_flow_setup(df_h4, syn_ms, syn_fib, curr_price, atr_val=10.0)
    r.case("scan_flow_setup", got=_setup_summary(flow),
           expected=expected["scan_flow_setup"])

    syn_stop_hunt = {"score": 50, "mode": "PREPARE", "ref": "MS1-P", "detail": "test",
                     "fade_target": piv["P"], "above_pivot": True, "lq": 30, "h": 10,
                     "r": 10, "c": 3}
    syn_rr = {"entry": curr_price, "long_stop": curr_price - 10,
              "short_stop": curr_price + 10, "dist_l": 10, "dist_s": 10,
              "rr_l_r1": 1.5, "rr_s_s1": 1.2, "delta_r2": 20, "delta_s2": 18}
    scenario = build_scenario_plan(curr_price, piv, mr_ms, "UP", syn_ms,
                                      syn_stop_hunt, syn_rr)
    r.case("build_scenario_plan",
           got={
               "battle_bias": scenario["battle_bias"],
               "above_pivot": scenario["above_pivot"],
               "a_n_targets": len(scenario["a"]["targets"]),
               "b_n_targets": len(scenario["b"]["targets"]),
               "c_range_truthy": bool(scenario["c"]["range"]),
           },
           expected=expected["build_scenario_plan"])

    return r.finish()


if __name__ == "__main__":
    sys.exit(main())
