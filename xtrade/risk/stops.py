"""Risk team — stop placement, stop-hunt detection, exec RR guide, trailing stops."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Optional


def calc_atr_stop(last_price, atr_d1, k=1.0):
    """ATR-based stop levels for long/short, plus the ATR floor."""
    af = round(atr_d1 * k, 2)
    return round(last_price - af, 2), round(last_price + af, 2), af


def calc_structural_stop(entry, direction, ict_result, ms, atr_floor, *,
                         buffer_frac=0.10, min_sl_frac=0.5, min_rr=1.5):
    """Structural SL/TP from SMC zones — High R:R asymmetry (P3.6). Pure.

    SL = just beyond the *protective* level whose break invalidates the setup:
    the nearest demand-zone low (BUY) / supply-zone high (SELL) below/above entry,
    else the nearest directional FVG edge, else the nearest invalidating swing,
    else the ATR floor. Offset outward by ``buffer_frac × atr_floor`` so a one-pip
    sweep doesn't take it out.

    TP = the next *opposing* liquidity pool — nearest BSL above (BUY) / SSL below
    (SELL) from ``ict_result['liquidity']`` — else an ATR-multiple target.

    Guards (critical for risk-based sizing): the SL is always on the correct side
    and **never tighter than ``min_sl_frac × atr_floor``** — the noise floor. An
    over-tight structural SL would otherwise drive a dangerously oversized
    risk-based lot that a minor spread widening could blow out, so it is clamped to
    exactly ``min_sl_frac × atr_floor`` (default 0.5 ATR). ``valid`` is False when
    no usable structure is found or the resulting R:R < ``min_rr`` (default 1.5), so
    the caller falls back to the ATR stop.

    Returns ``{sl, tp, sl_basis, tp_basis, risk, reward, rr, floored, valid}``.
    """
    atr_floor = atr_floor if atr_floor and atr_floor > 0 else max(abs(entry) * 0.003, 1e-9)
    buf = buffer_frac * atr_floor
    floor = max(min_sl_frac * atr_floor, 1e-9)
    demand = ict_result.get("demand", []) or []
    supply = ict_result.get("supply", []) or []
    fvg = ict_result.get("fvg", []) or []
    liq = ict_result.get("liquidity", {}) or {}
    floored = False

    if direction == "BUY":
        cands = [(z["low"], "demand") for z in demand
                 if z.get("low") is not None and z["low"] < entry]
        cands += [(z["bot"], "fvg") for z in fvg
                  if z.get("dir") == "BULL" and z.get("bot") is not None and z["bot"] < entry]
        cands += [(s["price"], "swing") for s in (ms.get("swing_lows") or [])
                  if s.get("price") is not None and s["price"] < entry]
        lvl, sl_basis = (max(cands, key=lambda c: c[0]) if cands else (None, "atr_floor"))
        sl = (lvl - buf) if lvl is not None else (entry - atr_floor)
        if entry - sl < floor:                       # noise-floor guard (>= 0.5 ATR)
            sl, floored = entry - floor, True
        pools = [p["price"] for p in (liq.get("bsl") or []) if p.get("price", 0) > entry]
        tp, tp_basis = (min(pools) - buf, "bsl") if pools else (entry + 3.0 * atr_floor, "atr")
    elif direction == "SELL":
        cands = [(z["high"], "supply") for z in supply
                 if z.get("high") is not None and z["high"] > entry]
        cands += [(z["top"], "fvg") for z in fvg
                  if z.get("dir") == "BEAR" and z.get("top") is not None and z["top"] > entry]
        cands += [(s["price"], "swing") for s in (ms.get("swing_highs") or [])
                  if s.get("price") is not None and s["price"] > entry]
        lvl, sl_basis = (min(cands, key=lambda c: c[0]) if cands else (None, "atr_floor"))
        sl = (lvl + buf) if lvl is not None else (entry + atr_floor)
        if sl - entry < floor:
            sl, floored = entry + floor, True
        pools = [p["price"] for p in (liq.get("ssl") or []) if p.get("price", 1e18) < entry]
        tp, tp_basis = (max(pools) + buf, "ssl") if pools else (entry - 3.0 * atr_floor, "atr")
    else:
        return {"sl": 0.0, "tp": 0.0, "sl_basis": "none", "tp_basis": "none",
                "risk": 0.0, "reward": 0.0, "rr": 0.0, "floored": False, "valid": False}

    risk = abs(entry - sl)
    reward = abs(tp - entry)
    rr = (reward / risk) if risk > 0 else 0.0
    return {"sl": round(sl, 2), "tp": round(tp, 2),
            "sl_basis": sl_basis, "tp_basis": tp_basis,
            "risk": round(risk, 4), "reward": round(reward, 4), "rr": round(rr, 2),
            "floored": floored, "valid": bool(rr >= min_rr and risk >= floor)}


def calc_stop_hunt(df, ms, curr_price, d_piv, mr_ms, atr_val):
    """Stop-Hunt Module — detect Smart Money liquidity sweeps.

    SH Score (0-100): probability of stop hunt
    Mode: RECLAIM / DISTRIBUTE / ACCUMULATE / PREPARE
    Reference: PDH / PDL / yHigh / yLow
    """
    if df is None or len(df) < 20:
        return {"score": 0, "mode": "N/A", "ref": "", "detail": "", "fade_target": 0}

    recent_high = df["high"].tail(10).max()
    recent_low = df["low"].tail(10).min()

    sh_score = 0
    mode = "PREPARE"
    ref = ""
    fade_target = d_piv["P"]
    dist_to_high = recent_high - curr_price
    dist_to_low = curr_price - recent_low

    above_pivot = curr_price > d_piv["P"]

    if above_pivot:
        if dist_to_high < atr_val * 0.3:
            mode = "RECLAIM"; ref = "PDH"; sh_score = 63
            fade_target = d_piv["P"]
        elif curr_price > mr_ms["MR1"]:
            mode = "DISTRIBUTE"; ref = "R1 zone"; sh_score = 55
            fade_target = d_piv["P"]
        else:
            mode = "PREPARE"; ref = "P-MR1"; sh_score = 40
    else:
        if dist_to_low < atr_val * 0.3:
            mode = "RECLAIM"; ref = "PDL"; sh_score = 63
            fade_target = d_piv["P"]
        elif curr_price < mr_ms["MS1"]:
            mode = "ACCUMULATE"; ref = "S1 zone"; sh_score = 55
            fade_target = d_piv["P"]
        else:
            mode = "PREPARE"; ref = "MS1-P"; sh_score = 40

    if ms.get("choch"):
        sh_score += 10
    if ms.get("bos_count", 0) >= 3:
        sh_score -= 10

    sh_score = max(0, min(100, sh_score))

    if mode == "RECLAIM" and above_pivot:
        detail = f"UPSIDE RECLAIM | Ref: {ref} | yHigh = stop pool → fade R1 → P"
    elif mode == "RECLAIM" and not above_pivot:
        detail = f"DOWNSIDE RECLAIM | Ref: {ref} | yLow = stop pool → fade S1 → P"
    elif mode == "DISTRIBUTE":
        detail = "DISTRIBUTE | ราคาอยู่สูง อาจกำลังกระจายก่อนลง"
    elif mode == "ACCUMULATE":
        detail = "ACCUMULATE | ราคาอยู่ต่ำ อาจกำลังสะสมก่อนขึ้น"
    else:
        detail = "PREPARE | รอสัญญาณ Break หรือ Reject"

    if above_pivot:
        h_score = int(30 * (1 if dist_to_high < atr_val * 0.5 else 0.3))
    else:
        h_score = int(30 * (1 if dist_to_low < atr_val * 0.5 else 0.3))

    return {
        "score": sh_score, "mode": mode, "ref": ref,
        "detail": detail, "fade_target": round(fade_target, 2),
        "above_pivot": above_pivot,
        "lq": min(99, max(0, sh_score - 10)),
        "h": min(99, h_score),
        "r": min(99, 25 if mode == "RECLAIM" else 10),
        "c": min(99, 8 if ms.get("choch") else 3),
    }


def calc_exec_rr_guide(curr_price, d_piv, mr_ms, atr_floor):
    """Long/Short stop guides + RR to R1/S1 + delta to R2/S2."""
    long_stop = round(curr_price - atr_floor, 2)
    short_stop = round(curr_price + atr_floor, 2)
    dist_l = round(curr_price - long_stop, 2)
    dist_s = round(short_stop - curr_price, 2)

    rr_l_r1 = round((d_piv["R1"] - curr_price) / dist_l, 2) if dist_l > 0 else 0
    rr_s_s1 = round((curr_price - d_piv["S1"]) / dist_s, 2) if dist_s > 0 else 0

    delta_r2 = round(d_piv["R2"] - curr_price, 2)
    delta_s2 = round(curr_price - d_piv["S2"], 2)

    return {
        "entry": round(curr_price, 2),
        "long_stop": long_stop, "short_stop": short_stop,
        "dist_l": dist_l, "dist_s": dist_s,
        "rr_l_r1": rr_l_r1, "rr_s_s1": rr_s_s1,
        "delta_r2": delta_r2, "delta_s2": delta_s2,
    }


# ─── Structure-based trailing stop ───────────────────────────────────────────

@dataclass
class TrailingState:
    """In-memory state for a single active position's trailing stop.

    Used by ``TrailingStopManager.update``; persists between ticks so the
    BE-move and best-price tracking are sticky (the stop never loosens).
    """
    side: str                       # "BUY" or "SELL"
    entry: float
    initial_sl: float
    current_sl: float
    initial_lot: float              # original size before partial closes
    current_lot: float              # remaining size after partial closes
    risk_per_unit: float            # |entry - initial_sl|
    moved_to_be: bool = False
    partial_taken: bool = False     # True once scale-out has fired
    best_price: float = 0.0         # MFE: highest high (BUY) or lowest low (SELL)
    trail_anchor: Optional[float] = None  # last swing used as trail
    last_update_reason: str = ""


@dataclass
class TrailingDecision:
    new_sl: float
    changed: bool
    reason: str
    r_multiple: float               # current profit in R units
    partial_close_lot: float = 0.0  # >0 means caller should close this lot
    partial_close_price: float = 0.0  # price at which partial fires


class TrailingStopManager:
    """Two-stage trade management.

    Stage A — Break-even: when price has travelled ``be_trigger_r`` * R in
    the trade's favor, snap SL to entry (+/- ``be_buffer`` for slippage).

    Stage B — Structure trail: once the move extends past ``trail_start_r``
    in profit, trail SL behind the most recent confirmed swing
    (low for longs, high for shorts) plus an ATR-scaled buffer. Never
    *loosens* the stop — only ratchets in the direction of the trade.

    Both stages are evaluated every call to ``update``; the manager is
    stateless across instances but tracks per-ticket state internally.
    """

    def __init__(
        self,
        *,
        be_trigger_r: float = 1.0,
        be_buffer: float = 0.0,
        trail_start_r: float = 1.5,
        atr_buffer_mult: float = 0.25,
        partial_tp_r: float = 1.0,
        partial_tp_fraction: float = 0.5,
        enable_partial_tp: bool = False,
    ):
        self.be_trigger_r = float(be_trigger_r)
        self.be_buffer = float(be_buffer)
        self.trail_start_r = float(trail_start_r)
        self.atr_buffer_mult = float(atr_buffer_mult)
        self.partial_tp_r = float(partial_tp_r)
        self.partial_tp_fraction = float(partial_tp_fraction)
        self.enable_partial_tp = bool(enable_partial_tp)
        self._state: dict[int, TrailingState] = {}

    # ── lifecycle ───────────────────────────────────────────────────────────

    def register(self, ticket: int, *, side: str, entry: float,
                  initial_sl: float, lot: float = 0.0) -> TrailingState:
        side = side.upper()
        if side not in ("BUY", "SELL"):
            raise ValueError(f"side must be BUY or SELL, got {side!r}")
        risk = abs(float(entry) - float(initial_sl))
        if risk <= 0:
            raise ValueError("initial_sl must differ from entry to compute R")
        state = TrailingState(
            side=side,
            entry=float(entry),
            initial_sl=float(initial_sl),
            current_sl=float(initial_sl),
            initial_lot=float(lot),
            current_lot=float(lot),
            risk_per_unit=risk,
            best_price=float(entry),
        )
        self._state[int(ticket)] = state
        return state

    def forget(self, ticket: int) -> None:
        self._state.pop(int(ticket), None)

    def state(self, ticket: int) -> Optional[TrailingState]:
        return self._state.get(int(ticket))

    # ── per-tick update ─────────────────────────────────────────────────────

    def update(
        self,
        ticket: int,
        *,
        current_price: float,
        swing_highs: Optional[Iterable[float]] = None,
        swing_lows: Optional[Iterable[float]] = None,
        atr: float = 0.0,
    ) -> TrailingDecision:
        """Recompute SL for this ticket. Returns the new SL (may equal old).

        ``swing_highs`` / ``swing_lows`` are iterables of recent confirmed
        swings (newest last). For a BUY we trail behind the most recent
        swing low *below current price*; for a SELL we trail behind the
        most recent swing high *above current price*.
        """
        st = self._state.get(int(ticket))
        if st is None:
            raise KeyError(f"ticket {ticket} not registered with TrailingStopManager")

        curr = float(current_price)
        old_sl = st.current_sl
        reason = "HOLD"

        # Track MFE for the position.
        if st.side == "BUY":
            if curr > st.best_price:
                st.best_price = curr
            r_multiple = (curr - st.entry) / st.risk_per_unit
        else:
            if curr < st.best_price or st.best_price == st.entry:
                st.best_price = curr
            r_multiple = (st.entry - curr) / st.risk_per_unit

        # ── Stage A: break-even ──────────────────────────────────────────
        if not st.moved_to_be and r_multiple >= self.be_trigger_r:
            if st.side == "BUY":
                be_level = st.entry + self.be_buffer
                if be_level > st.current_sl:
                    st.current_sl = be_level
                    st.moved_to_be = True
                    reason = f"BE_MOVE @{r_multiple:.2f}R"
            else:
                be_level = st.entry - self.be_buffer
                if be_level < st.current_sl:
                    st.current_sl = be_level
                    st.moved_to_be = True
                    reason = f"BE_MOVE @{r_multiple:.2f}R"

        # ── Stage A2: partial take-profit (scale-out) ────────────────────
        partial_lot = 0.0
        partial_price = 0.0
        if (self.enable_partial_tp and not st.partial_taken
                and r_multiple >= self.partial_tp_r
                and st.initial_lot > 0):
            partial_lot = round(st.initial_lot * self.partial_tp_fraction, 2)
            if partial_lot >= 0.01:
                partial_price = curr
                st.partial_taken = True
                st.current_lot = round(st.initial_lot - partial_lot, 2)
                reason = (f"PARTIAL_TP {partial_lot}lot @{partial_price:.2f} "
                          f"({r_multiple:.2f}R)")

        # ── Stage B: structure trail ─────────────────────────────────────
        if r_multiple >= self.trail_start_r:
            buffer = max(0.0, atr * self.atr_buffer_mult)
            if st.side == "BUY" and swing_lows is not None:
                lows_below = [float(l) for l in swing_lows
                              if float(l) < curr and float(l) > st.entry - st.risk_per_unit]
                if lows_below:
                    anchor = max(lows_below)
                    candidate = anchor - buffer
                    if candidate > st.current_sl:
                        st.current_sl = candidate
                        st.trail_anchor = anchor
                        reason = f"TRAIL_SWING_LOW {anchor:.2f} @{r_multiple:.2f}R"
            elif st.side == "SELL" and swing_highs is not None:
                highs_above = [float(h) for h in swing_highs
                               if float(h) > curr and float(h) < st.entry + st.risk_per_unit]
                if highs_above:
                    anchor = min(highs_above)
                    candidate = anchor + buffer
                    if candidate < st.current_sl:
                        st.current_sl = candidate
                        st.trail_anchor = anchor
                        reason = f"TRAIL_SWING_HIGH {anchor:.2f} @{r_multiple:.2f}R"

        changed = st.current_sl != old_sl
        st.last_update_reason = reason if (changed or partial_lot > 0) else "HOLD"
        return TrailingDecision(
            new_sl=round(st.current_sl, 2),
            changed=changed,
            reason=st.last_update_reason,
            r_multiple=round(r_multiple, 3),
            partial_close_lot=partial_lot,
            partial_close_price=round(partial_price, 2),
        )


def extract_swings(market_structure: dict, *, last_n: int = 6) -> tuple[list, list]:
    """Pull the most recent swing-high and swing-low prices from an MS dict.

    Handles the structure produced by ``xtrade.quant.smc.detect_market_structure``:
    ``swing_highs`` / ``swing_lows`` are lists of dicts with a ``price`` key.
    """
    hs = market_structure.get("swing_highs", []) if market_structure else []
    ls = market_structure.get("swing_lows", []) if market_structure else []
    highs = [float(s["price"]) for s in hs[-last_n:] if "price" in s]
    lows = [float(s["price"]) for s in ls[-last_n:] if "price" in s]
    return highs, lows


def update_sl_mt5(ticket: int, new_sl: float, *, symbol: Optional[str] = None):
    """Send a TRADE_ACTION_SLTP to MT5 to update a position's SL.

    Returns ``(result, message)`` matching the rest of the execution layer.
    Imported lazily so this module remains usable in headless tests.
    """
    try:
        import MetaTrader5 as mt5
    except ImportError:
        return None, "MT5 not available"

    from xtrade.config import DEFAULTS
    try:
        from xtrade.data import ensure_mt5                     # dashboard: data layer
    except ImportError:                                        # engine: no xtrade.data pkg
        from xtrade.engineering.mt5_client import ensure_mt5

    if not ensure_mt5():
        return None, "MT5 disconnected"

    pos = mt5.positions_get(ticket=int(ticket))
    if not pos:
        return None, f"Position #{ticket} not found"
    p = pos[0]
    sym = symbol or p.symbol or DEFAULTS.symbol
    si = mt5.symbol_info(sym)
    digits = si.digits if si else 2

    req = {
        "action": mt5.TRADE_ACTION_SLTP,
        "symbol": sym,
        "position": int(ticket),
        "sl": round(float(new_sl), digits),
        "tp": float(p.tp),
        "magic": 234000,
    }
    res = mt5.order_send(req)
    if res is None or res.retcode != mt5.TRADE_RETCODE_DONE:
        code = res.retcode if res is not None else "None"
        return None, f"SL update failed [{code}]"
    return res, f"✅ SL → {round(float(new_sl), digits)} on #{ticket}"
