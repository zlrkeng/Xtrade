"""Workflow — P1.5 live trade-management loop.

``manage_open_positions`` drives the shared, stateful ``TrailingStopManager``
(break-even -> structure-trail -> partial-TP) over EVERY open position on a
per-bar cadence, then applies its decisions through the right broker:

  * PAPER  -> ``SimulatedBroker.manage_trail`` (the tested paper path; books
              SL_UPDATE / PARTIAL_TP records to the paper log).
  * LIVE   -> ``stops.update_sl_mt5`` (TRADE_ACTION_SLTP) +
              ``execution.partial_close_pos`` (scale-out). Gated by the
              ``Settings.enable_live_management`` safety flag (default OFF) so
              the loop never touches a live order unless explicitly armed.

The DECISION engine is identical in both modes (one ``TrailingStopManager``), so
the live path is validated by the paper path + the existing trailing/partial
golden tests. Wired into the daemon (``kill_switch_loop.tick``) so it runs every
armed cycle. Part of the unified MUST_MATCH core.
"""
from __future__ import annotations

from typing import Optional

from xtrade.config import DEFAULTS


def _trailing_from_settings(settings):
    """Build a TrailingStopManager from the P1 trade-management config knobs."""
    from xtrade.risk.stops import TrailingStopManager
    return TrailingStopManager(
        be_trigger_r=1.0,
        trail_start_r=1.5,
        atr_buffer_mult=float(getattr(settings, "trail_atr_mult", 0.5)),
        partial_tp_r=float(getattr(settings, "tp1_r", 1.0)),
        partial_tp_fraction=float(getattr(settings, "tp1_close_fraction", 0.5)),
        enable_partial_tp=bool(getattr(settings, "trail_enabled", True)),
    )


def manage_open_positions(*, mode: str = "LIVE",
                           symbol: Optional[str] = None,
                           current_price: float,
                           swing_highs: Optional[list] = None,
                           swing_lows: Optional[list] = None,
                           atr: float = 0.0,
                           broker=None,
                           trailing=None,
                           settings=None,
                           trade_log_file: Optional[str] = None,
                           enable_live: Optional[bool] = None) -> dict:
    """Manage every open position for one bar. Returns a summary::

        {"mode", "managed": [{ticket, sl_changed, new_sl, partial_lot, reason}],
         "skipped": bool, "reason": str}

    ``current_price`` / ``swing_highs`` / ``swing_lows`` / ``atr`` are the bar
    context (use ``fetch_management_context`` to build them from a data source).
    """
    mode = (mode or "LIVE").upper()
    symbol = symbol or DEFAULTS.symbol
    settings = settings or DEFAULTS
    managed: list = []

    # ── PAPER — delegate to the SimulatedBroker's tested manage_trail ─────────
    if mode == "PAPER":
        if broker is None:
            from xtrade.workflow.paper_trading import SimulatedBroker
            broker = SimulatedBroker()
        for p in broker.list_open(trade_log_file):
            ticket = int(p["ticket"])
            d = broker.manage_trail(ticket, current_price=float(current_price),
                                     swing_highs=swing_highs, swing_lows=swing_lows,
                                     atr=float(atr), paper_log_file=trade_log_file)
            if d.changed or d.partial_close_lot > 0:
                managed.append({"ticket": ticket, "sl_changed": d.changed,
                                 "new_sl": d.new_sl, "partial_lot": d.partial_close_lot,
                                 "reason": d.reason})
        return {"mode": "PAPER", "managed": managed, "skipped": False, "reason": "OK"}

    # ── LIVE — hard safety gate ──────────────────────────────────────────────
    enable_live = (enable_live if enable_live is not None
                   else bool(getattr(settings, "enable_live_management", False)))
    if not enable_live:
        return {"mode": "LIVE", "managed": [], "skipped": True,
                "reason": "enable_live_management is OFF (safety flag)"}

    from xtrade.engineering.execution import get_positions, partial_close_pos
    from xtrade.engineering.persistence import load_log
    from xtrade.risk.stops import update_sl_mt5

    if trailing is None:
        trailing = _trailing_from_settings(settings)

    # Original (opening) SL per ticket from the trade log — needed to compute the
    # R-multiple after the live SL has already been ratcheted on a prior bar.
    log_path = trade_log_file or DEFAULTS.trade_log_file
    opens: dict = {}
    try:
        for t in load_log(log_path):
            if ("profit" not in t and t.get("ticket") is not None
                    and "sl" in t and "entry" in t
                    and t.get("event") not in ("SL_UPDATE", "PARTIAL_TP")):
                opens[t["ticket"]] = t
    except Exception:
        pass

    for pos in get_positions(symbol=symbol):
        ticket = int(getattr(pos, "ticket", 0))
        is_buy = getattr(pos, "type", 0) == 0          # mt5.POSITION_TYPE_BUY == 0
        side = "BUY" if is_buy else "SELL"
        entry = float(getattr(pos, "price_open", 0.0))
        cur_sl = float(getattr(pos, "sl", 0.0) or 0.0)
        vol = float(getattr(pos, "volume", 0.0))

        # Rehydrate the trailing state from the ORIGINAL sl (so R is correct),
        # then sync the position's actual current sl + break-even status.
        if trailing.state(ticket) is None:
            init_sl = float((opens.get(ticket) or {}).get("sl", cur_sl) or cur_sl)
            try:
                trailing.register(ticket, side=side, entry=entry, initial_sl=init_sl, lot=vol)
            except ValueError:
                continue
            st = trailing.state(ticket)
            if st is not None and cur_sl:
                st.current_sl = cur_sl
                if (is_buy and cur_sl >= entry) or (not is_buy and cur_sl <= entry):
                    st.moved_to_be = True

        d = trailing.update(ticket, current_price=float(current_price),
                            swing_highs=swing_highs, swing_lows=swing_lows, atr=float(atr))
        if d.changed:
            update_sl_mt5(ticket, d.new_sl, symbol=symbol)
        if d.partial_close_lot > 0:
            partial_close_pos(ticket, d.partial_close_lot, symbol=symbol,
                              trade_log_file=log_path)
        if d.changed or d.partial_close_lot > 0:
            managed.append({"ticket": ticket, "sl_changed": d.changed,
                             "new_sl": d.new_sl, "partial_lot": d.partial_close_lot,
                             "reason": d.reason})

    return {"mode": "LIVE", "managed": managed, "skipped": False, "reason": "OK"}


def fetch_management_context(symbol: Optional[str] = None, *,
                             settings=None, source=None) -> Optional[dict]:
    """Best-effort per-bar context for ``manage_open_positions`` — current price,
    recent confirmed swings, and ATR — pulled from the data layer. Resilient to
    the engine/dashboard data-layer split; returns None on any failure so a tick
    that can't fetch bars simply skips management (the kill switch is unaffected).
    """
    symbol = symbol or DEFAULTS.symbol
    settings = settings or DEFAULTS
    try:
        df_h4 = None
        df_d = None
        try:                                           # engine: DataSource abstraction
            from xtrade.engineering.datasource import get_default_source
            src = source or get_default_source()
            df_h4 = src.get_ohlcv(symbol, settings.timeframe, settings.bars)
            df_d = src.get_daily_ohlcv(symbol, 400)
        except ImportError:                            # dashboard: data layer
            from xtrade.data import get_ohlcv, get_daily_ohlcv, TF_MAP
            df_h4 = get_ohlcv(symbol, TF_MAP.get(settings.timeframe), settings.bars)
            df_d = get_daily_ohlcv(symbol, 400)
        if df_h4 is None or len(df_h4) == 0:
            return None

        from xtrade.quant.smc import detect_market_structure
        from xtrade.risk.stops import extract_swings
        from xtrade.quant.indicators import calc_atr_wilder

        ms = detect_market_structure(df_h4, n=settings.swing_order)
        highs, lows = extract_swings(ms, last_n=8)
        atr = 0.0
        try:
            atr = float(calc_atr_wilder(df_d if df_d is not None else df_h4,
                                        settings.atr_period))
        except Exception:
            atr = 0.0
        return {"current_price": round(float(df_h4["close"].iloc[-1]), 2),
                "swing_highs": highs, "swing_lows": lows, "atr": atr}
    except Exception:
        return None
