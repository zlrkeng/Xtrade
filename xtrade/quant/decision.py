"""Quant team — AI decision engine.

Terminal Quant function. Combines tool scores, group confluence, context
modifiers (news/volatility/session/chase/structure) into a single BUY/SELL/WAIT
verdict with confidence, size, and timing.
"""
from __future__ import annotations


def ai_decision_engine(tool_scores, weighted_bull, news_status, vol_regime, vol_scale,
                       sess_active, sess_overlap, ms, live_pct, gate_thr,
                       trend_dir, conf_grade, curr_price, d_piv, mr_ms, atr_floor):
    """AI Decision Layer — combines every signal into a unified action.

    Output keys: score, action, action_emoji, confidence, size, timing,
    confluence_mult, group_bias, bull_groups, bear_groups, reasons, penalties.
    """

    base_score = (weighted_bull - 50) * 2

    groups = {
        "trend": ["Trend H4", "MTF Trend"],
        "prob": ["Prob H/L", "VWAP", "Pivot"],
        "ict": ["ICT Zones", "VRVP"],
        "flow": ["Volume"],
        "reversal": ["TD Sequential", "Fib D1+W1"],
    }

    group_bias = {}
    for gname, members in groups.items():
        g_scores = [t for t in tool_scores if t["name"] in members]
        if g_scores:
            g_bull = sum(t.get("bull_pct", 50) for t in g_scores) / len(g_scores)
            group_bias[gname] = "BULL" if g_bull > 55 else "BEAR" if g_bull < 45 else "NEUTRAL"
        else:
            group_bias[gname] = "NEUTRAL"

    bull_groups = sum(1 for v in group_bias.values() if v == "BULL")
    bear_groups = sum(1 for v in group_bias.values() if v == "BEAR")
    max_groups = max(bull_groups, bear_groups)

    if max_groups >= 5:
        confluence_mult = 1.6
    elif max_groups >= 4:
        confluence_mult = 1.4
    elif max_groups >= 3:
        confluence_mult = 1.2
    else:
        confluence_mult = 1.0

    score = base_score * confluence_mult

    reasons = []
    penalties = []

    if news_status == "DANGER":
        score *= 0.0
        penalties.append("⛔ News DANGER → score = 0")
    elif news_status == "CAUTION":
        score *= 0.6
        penalties.append("📰 News CAUTION → score ×0.6")

    if vol_regime == "EXTREME":
        score *= 0.7
        penalties.append("🌋 Vol EXTREME → score ×0.7")
    elif vol_regime == "LOW":
        score *= 0.8
        penalties.append("😴 Vol LOW → score ×0.8")

    if not sess_active:
        score *= 0.3
        penalties.append("💤 Market CLOSED → score ×0.3")
    elif sess_overlap:
        score *= 1.15
        reasons.append("🔥 Session OVERLAP → bonus ×1.15")

    if live_pct > gate_thr:
        score *= 0.5
        penalties.append(f"🏃 Chase Gate ({live_pct:.0f}% > {gate_thr}%) → score ×0.5")

    if ms.get("phase") == "IMPULSE" and ms.get("bos_count", 0) >= 3:
        if (score > 0 and ms.get("bos_dir") == "BULL") or (score < 0 and ms.get("bos_dir") == "BEAR"):
            score *= 1.1
            reasons.append("📐 Structure IMPULSE aligned → ×1.1")
    if ms.get("choch"):
        if (score > 0 and ms.get("bos_dir") == "BEAR") or (score < 0 and ms.get("bos_dir") == "BULL"):
            score *= 0.7
            penalties.append("⚠️ CHoCH detected → ×0.7")

    score = max(-100, min(100, round(score)))

    if score >= 60:
        action = "STRONG BUY"; action_emoji = "🟢🟢"
    elif score >= 30:
        action = "BUY"; action_emoji = "🟢"
    elif score >= 10:
        action = "LEAN BUY"; action_emoji = "🟢"
    elif score <= -60:
        action = "STRONG SELL"; action_emoji = "🔴🔴"
    elif score <= -30:
        action = "SELL"; action_emoji = "🔴"
    elif score <= -10:
        action = "LEAN SELL"; action_emoji = "🔴"
    else:
        action = "WAIT"; action_emoji = "⚪"

    abs_score = abs(score)
    if news_status == "DANGER" or not sess_active:
        size = "SKIP"
    elif abs_score >= 60 and conf_grade == "HIGH":
        size = "FULL"
    elif abs_score >= 40:
        size = "HALF"
    elif abs_score >= 20:
        size = "QUARTER"
    else:
        size = "SKIP"

    if news_status == "DANGER":
        timing = "WAIT NEWS"
    elif not sess_active:
        timing = "WAIT SESSION"
    elif live_pct > gate_thr:
        timing = "WAIT PULLBACK"
    elif abs_score >= 30:
        timing = "NOW"
    else:
        timing = "WAIT SIGNAL"

    confidence = min(99, int(abs_score * 0.8 + confluence_mult * 15))

    bull_tools = sorted([t for t in tool_scores if t.get("bull_pct", 50) > 55],
                        key=lambda x: x.get("bull_pct", 50) * x["weight"], reverse=True)[:3]
    bear_tools = sorted([t for t in tool_scores if t.get("bull_pct", 50) < 45],
                        key=lambda x: (100 - x.get("bull_pct", 50)) * x["weight"], reverse=True)[:3]

    for t in bull_tools:
        reasons.append(f"▲ {t['icon']} {t['name']}: {t['detail'][:35]}")
    for t in bear_tools:
        reasons.append(f"▼ {t['icon']} {t['name']}: {t['detail'][:35]}")

    return {
        "score": score,
        "action": action, "action_emoji": action_emoji,
        "confidence": confidence,
        "size": size, "timing": timing,
        "confluence_mult": confluence_mult,
        "group_bias": group_bias,
        "bull_groups": bull_groups, "bear_groups": bear_groups,
        "reasons": reasons, "penalties": penalties,
    }
