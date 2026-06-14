"""Quant team — volume-divergence veto for entries at ATLAS/Matrix zones.

The ATLAS/Matrix zone detectors stay authoritative on *where* price is
significant. This module only answers *whether* there is institutional
volume backing the proposed entry. If the price action is not supported
by volume (price-vs-volume divergence, dead tape, or counter-flow CVD),
the entry is vetoed.

Inputs are the per-bar volume frame produced by ``calc_volume_all`` —
no recomputation here, just a tight, deterministic veto rule.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import numpy as np
import pandas as pd


@dataclass
class VolumeVetoResult:
    allow: bool
    reason: str
    cvd_recent: float           # cumulative volume delta on last N bars
    delta_momentum: float       # short-vs-long delta acceleration
    vol_ratio: float            # tick volume / 20-bar avg
    divergence: int             # +1 bullish div, -1 bearish div, 0 none
    score: int                  # 0-100 confirmation strength


def _safe_float(value, default: float = 0.0) -> float:
    try:
        f = float(value)
    except (TypeError, ValueError):
        return default
    if f != f:  # NaN
        return default
    return f


def volume_confirms(
    df_vol: pd.DataFrame,
    signal: str,
    *,
    window: int = 5,
    min_vol_ratio: float = 0.7,
    cvd_align_threshold: float = 0.0,
) -> VolumeVetoResult:
    """Return whether tick-volume / CVD / delta-momentum supports ``signal``.

    Parameters
    ----------
    df_vol
        Output of ``xtrade.quant.volume.calc_volume_all`` — must contain
        ``bull_vol``, ``bear_vol``, ``delta_momentum``, ``vol_ratio``,
        ``vp_divergence``.
    signal
        ``"BUY"`` / ``"SELL"`` / ``"WAIT"``. ``"WAIT"`` always returns allow.
    window
        Number of recent bars to integrate the CVD over. 5 captures the
        flow into the proposed entry without picking up stale balance.
    min_vol_ratio
        Floor on the latest bar's volume / 20-bar avg. Below this the tape
        is too thin to confirm a zone entry.
    cvd_align_threshold
        Recent CVD must be ``> threshold`` for BUY (or ``< -threshold`` for
        SELL). ``0`` means we just need the sign to agree.
    """
    if signal not in ("BUY", "SELL"):
        return VolumeVetoResult(True, "NO_SIGNAL", 0.0, 0.0, 0.0, 0, 0)

    if df_vol is None or len(df_vol) < window + 2:
        return VolumeVetoResult(True, "INSUFFICIENT_BARS", 0.0, 0.0, 0.0, 0, 0)

    required = ("bull_vol", "bear_vol", "delta_momentum", "vol_ratio", "vp_divergence")
    if not all(col in df_vol.columns for col in required):
        return VolumeVetoResult(True, "MISSING_COLS", 0.0, 0.0, 0.0, 0, 0)

    tail = df_vol.tail(window)
    cvd_recent = float(tail["bull_vol"].sum() - tail["bear_vol"].sum())

    last = df_vol.iloc[-1]
    delta_mom = _safe_float(last.get("delta_momentum"))
    vol_ratio = _safe_float(last.get("vol_ratio"), default=1.0)
    divergence = int(last.get("vp_divergence", 0) or 0)

    score = 0
    reasons = []

    # Reject dead tape — institutional moves print volume.
    if vol_ratio < min_vol_ratio:
        return VolumeVetoResult(
            allow=False,
            reason=f"DEAD_TAPE vol_ratio={vol_ratio:.2f} < {min_vol_ratio:.2f}",
            cvd_recent=cvd_recent, delta_momentum=delta_mom,
            vol_ratio=vol_ratio, divergence=divergence, score=0,
        )

    if signal == "BUY":
        cvd_ok = cvd_recent > cvd_align_threshold
        delta_ok = delta_mom > 0
        # vp_divergence == -1 is bearish divergence (price up, vol down) → veto BUY
        div_block = divergence == -1
        if cvd_ok:
            score += 40
            reasons.append(f"CVD+{cvd_recent:.0f}")
        if delta_ok:
            score += 30
            reasons.append(f"deltaMom+{delta_mom:.0f}")
        if vol_ratio >= 1.0:
            score += 20
            reasons.append(f"vol×{vol_ratio:.2f}")
        if not div_block:
            score += 10

        if div_block:
            return VolumeVetoResult(
                False,
                f"BEARISH_DIVERGENCE on BUY (price↑ / vol↓)",
                cvd_recent, delta_mom, vol_ratio, divergence, score,
            )
        if not cvd_ok and not delta_ok:
            return VolumeVetoResult(
                False,
                f"NO_VOLUME_BACKING cvd={cvd_recent:.0f}, deltaMom={delta_mom:.0f}",
                cvd_recent, delta_mom, vol_ratio, divergence, score,
            )

    else:  # SELL
        cvd_ok = cvd_recent < -cvd_align_threshold
        delta_ok = delta_mom < 0
        div_block = divergence == 1   # bullish div = sellers exhausted → veto SELL
        if cvd_ok:
            score += 40
            reasons.append(f"CVD{cvd_recent:.0f}")
        if delta_ok:
            score += 30
            reasons.append(f"deltaMom{delta_mom:.0f}")
        if vol_ratio >= 1.0:
            score += 20
            reasons.append(f"vol×{vol_ratio:.2f}")
        if not div_block:
            score += 10

        if div_block:
            return VolumeVetoResult(
                False,
                "BULLISH_DIVERGENCE on SELL (price↓ / vol↑)",
                cvd_recent, delta_mom, vol_ratio, divergence, score,
            )
        if not cvd_ok and not delta_ok:
            return VolumeVetoResult(
                False,
                f"NO_VOLUME_BACKING cvd={cvd_recent:.0f}, deltaMom={delta_mom:.0f}",
                cvd_recent, delta_mom, vol_ratio, divergence, score,
            )

    return VolumeVetoResult(
        allow=True,
        reason="VOLUME_OK " + " ".join(reasons),
        cvd_recent=cvd_recent, delta_momentum=delta_mom,
        vol_ratio=vol_ratio, divergence=divergence, score=min(100, score),
    )
