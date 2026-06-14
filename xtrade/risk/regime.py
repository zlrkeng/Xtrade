"""Risk team — volatility regime classifier + dynamic entry threshold.

Maps ADR percentile to a regime label + scale factor. Higher regimes loosen
thresholds (wider CZ, looser confluence) so the system adapts to noise.

Also exposes ``regime_min_confidence`` and ``regime_entry_gate`` — the
entry-side filter layer that demands a higher confidence score (or pauses
trading entirely) when volatility is EXTREME. The ATLAS/Matrix zone-id
modules remain untouched; this only governs WHETHER to act on their output.
"""
from __future__ import annotations

from typing import Tuple


def detect_volatility_regime(adr, adr_pctile):
    """Classify ADR percentile → (regime, scale_factor).

    EXTREME (>=90): scale 2.0, widens all thresholds
    HIGH (>=70): scale 1.5
    NORMAL (>=30): scale 1.0
    LOW (else): scale 0.7, tightens zones
    """
    if adr_pctile >= 90:
        return "EXTREME", 2.0
    elif adr_pctile >= 70:
        return "HIGH", 1.5
    elif adr_pctile >= 30:
        return "NORMAL", 1.0
    else:
        return "LOW", 0.7


# Static base threshold used by legacy callers (mirrors previous behavior).
BASE_MIN_CONFIDENCE = 65

# Per-regime minimum confidence to take a trade. EXTREME effectively
# pauses trading by demanding 85+; NORMAL keeps the legacy 65 floor.
_REGIME_MIN_CONF = {
    "LOW":     60,
    "NORMAL":  65,
    "HIGH":    72,
    "EXTREME": 85,
}

# When the regime is EXTREME and the news status is DANGER/CAUTION we
# force a hard pause regardless of confidence.
_HARD_PAUSE_REGIMES = {"EXTREME"}


def regime_min_confidence(vol_regime: str, *, base: int = BASE_MIN_CONFIDENCE) -> int:
    """Return the minimum confidence (0-100) required to enter under a regime.

    `base` lets callers override the NORMAL anchor if they tune a different
    house threshold; other regimes scale proportionally around it.
    """
    if vol_regime not in _REGIME_MIN_CONF:
        return int(base)
    static = _REGIME_MIN_CONF[vol_regime]
    if base == BASE_MIN_CONFIDENCE:
        return static
    delta = static - _REGIME_MIN_CONF["NORMAL"]
    return max(0, min(100, int(base) + delta))


def regime_entry_gate(
    confidence: float,
    vol_regime: str,
    *,
    base: int = BASE_MIN_CONFIDENCE,
    news_status: str = "CLEAR",
) -> Tuple[bool, str, int]:
    """Decide whether to permit entry given confidence + regime + news.

    Returns ``(allow, reason, threshold_used)``.

    Rules:
      * EXTREME regime with news != CLEAR → hard pause (no trade).
      * Confidence < per-regime threshold → reject.
      * Otherwise allow.
    """
    threshold = regime_min_confidence(vol_regime, base=base)

    if vol_regime in _HARD_PAUSE_REGIMES and news_status != "CLEAR":
        return False, f"REGIME_PAUSE: {vol_regime} + news {news_status}", threshold

    if float(confidence) < threshold:
        return (
            False,
            f"CONF_BELOW_REGIME_THR: conf={confidence:.0f} < {threshold} ({vol_regime})",
            threshold,
        )

    return True, "OK", threshold
