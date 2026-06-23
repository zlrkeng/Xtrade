"""Order execution, position management, deal history (live MT5).

Replaces v26 lines 3030-3181. All functions accept `symbol` (and where
relevant `trade_log_file`) as keyword args; the dashboard passes the
current sidebar value, tests pass any value explicitly. Defaults fall
through to `xtrade.config.DEFAULTS`.
"""
from __future__ import annotations

from datetime import datetime, timedelta

import MetaTrader5 as mt5

from xtrade.config import DEFAULTS
from xtrade.engineering.mt5_client import ensure_mt5
from xtrade.engineering.persistence import load_log, save_trade_log


def execute_trade(signal, entry, sl, tp, lot_size, *, symbol=None, trade_log_file=None,
                   skip_risk_checks=False, strategy=None, regime=None):
    """Production-grade order execution.

    Auto-detect digits and filling policy, reconnect MT5 if disconnected,
    validate lot size within broker limits. By default, runs the Stage 7 risk
    preconditions (kill switch + exposure cap) before placing the order; pass
    `skip_risk_checks=True` to bypass (paper-trading, backtests, admin paths).
    """
    symbol = symbol or DEFAULTS.symbol
    trade_log_file = trade_log_file or DEFAULTS.trade_log_file

    if not ensure_mt5():
        return None, "MT5 disconnected — cannot send order"

    si = mt5.symbol_info(symbol)
    if si is None:
        return None, f"Symbol {symbol} not found"
    if not si.visible:
        mt5.symbol_select(symbol, True)

    digits = si.digits
    tick = mt5.symbol_info_tick(symbol)
    if tick is None:
        return None, "Cannot get tick data"
    price = round(tick.ask if signal == "BUY" else tick.bid, digits)

    # ── Stage 7 + Section 2 risk preconditions (lazy-imported to keep this
    # module's surface stable). Order matters: cheapest / most-decisive
    # checks first. Each gate returns 🚫 <gate>: <reason> on rejection. ──
    if not skip_risk_checks:
        from xtrade.risk.kill_switch import assess_kill_switch
        from xtrade.risk.exposure import check_exposure
        from xtrade.portfolio.compliance import check_compliance

        # Tiers 0-2 consolidated into ONE verdict (P1.4): force-flat override,
        # realized daily-loss / consecutive-loss, and the unrealized-DD circuit
        # (whose FLATTEN threshold = the 35% MaxDD KPI minus a safety margin).
        ks = assess_kill_switch(mode="LIVE", symbol=symbol, trade_log_file=trade_log_file)
        if not ks.allow:
            return None, f"🚫 Kill switch [{ks.tier}]: {ks.reason}"

        # 4. Infrastructure health (opt-in via Settings.require_health_checks)
        if DEFAULTS.require_health_checks:
            from xtrade.engineering.health import run_all_checks
            # MT5 is already gated by ensure_mt5 above; skip to avoid a
            # second round-trip per order. Heartbeat + clock-drift remain.
            health = run_all_checks(skip_mt5=True)
            if not health.ok:
                failed = ", ".join(f"{c.name}: {c.reason}" for c in health.failed)
                return None, f"🚫 Health check failed — {failed}"

        # 5. Exposure cap (concurrent positions, gross notional)
        ok, reason = check_exposure(lot_size, price, symbol=symbol)
        if not ok:
            return None, f"🚫 Exposure cap: {reason}"

        # 6. Compliance (whitelist/blacklist, hours, weekdays, max trades/day)
        verdict = check_compliance(symbol, trade_log_file=trade_log_file)
        if not verdict.allow:
            return None, f"🚫 Compliance ({verdict.rule}): {verdict.reason}"
    sl = round(sl, digits)
    tp = round(tp, digits)

    lot_min = si.volume_min
    lot_max = si.volume_max
    lot_step = si.volume_step
    lot_size = max(lot_min, min(lot_max, round(lot_size / lot_step) * lot_step))
    lot_size = round(lot_size, 2)

    filling_type = si.filling_mode
    if filling_type & mt5.SYMBOL_FILLING_FOK:
        fill_mode = mt5.ORDER_FILLING_FOK
    elif filling_type & mt5.SYMBOL_FILLING_IOC:
        fill_mode = mt5.ORDER_FILLING_IOC
    else:
        fill_mode = mt5.ORDER_FILLING_RETURN

    otype = mt5.ORDER_TYPE_BUY if signal == "BUY" else mt5.ORDER_TYPE_SELL
    req = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": symbol,
        "volume": lot_size,
        "type": otype,
        "price": price,
        "sl": sl,
        "tp": tp,
        "deviation": 20,
        "magic": 234000,
        "comment": f"WINTERv4_{signal}_{datetime.now().strftime('%H%M%S')}",
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": fill_mode,
    }

    check = mt5.order_check(req)
    if check is None:
        return None, f"Order check failed: {mt5.last_error()}"
    if check.retcode != 0:
        return None, f"Pre-check failed [{check.retcode}]: {check.comment}"

    res = mt5.order_send(req)
    if res.retcode != mt5.TRADE_RETCODE_DONE:
        return None, f"Error {res.retcode}: {res.comment}"
    _open_rec = {
        "ts": datetime.now().isoformat(),
        "ticket": res.order,
        "signal": signal,
        "entry": price,
        "sl": sl,
        "tp": tp,
        "lot": lot_size,
        "strategy": strategy or "default",
    }
    # Point-in-time volatility regime, stamped only when the caller supplies it.
    # Pure metadata: NEVER read by any order/sizing/gate logic. Omitted when None
    # so every existing caller's record stays byte-identical (behaviour-neutral).
    if regime is not None:
        _open_rec["regime"] = regime
    save_trade_log(_open_rec, trade_log_file=trade_log_file)
    return res, f"✅ Order #{res.order} sent! {signal} {lot_size}lot @{price}"


def get_positions(*, symbol=None):
    symbol = symbol or DEFAULTS.symbol
    pos = mt5.positions_get(symbol=symbol)
    return list(pos) if pos else []


def close_pos(ticket, *, symbol=None, trade_log_file=None):
    """Close position and log the result."""
    symbol = symbol or DEFAULTS.symbol
    trade_log_file = trade_log_file or DEFAULTS.trade_log_file

    if not ensure_mt5():
        return None, "MT5 disconnected"
    pos = mt5.positions_get(ticket=ticket)
    if not pos:
        return None, "Not found"
    p = pos[0]
    otype = mt5.ORDER_TYPE_SELL if p.type == mt5.POSITION_TYPE_BUY else mt5.ORDER_TYPE_BUY
    si = mt5.symbol_info(symbol)
    digits = si.digits if si else 2
    tick = mt5.symbol_info_tick(symbol)
    if tick is None:
        return None, "Cannot get tick"
    price = round(tick.bid if p.type == mt5.POSITION_TYPE_BUY else tick.ask, digits)

    fill_mode = mt5.ORDER_FILLING_IOC
    if si:
        fm = si.filling_mode
        if fm & mt5.SYMBOL_FILLING_FOK:
            fill_mode = mt5.ORDER_FILLING_FOK
        elif fm & mt5.SYMBOL_FILLING_IOC:
            fill_mode = mt5.ORDER_FILLING_IOC
        else:
            fill_mode = mt5.ORDER_FILLING_RETURN

    req = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": symbol,
        "volume": p.volume,
        "type": otype,
        "position": ticket,
        "price": price,
        "deviation": 20,
        "magic": 234000,
        "comment": "WINTERv4_Close",
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": fill_mode,
    }
    res = mt5.order_send(req)
    if res.retcode == mt5.TRADE_RETCODE_DONE:
        side = "BUY" if p.type == mt5.POSITION_TYPE_BUY else "SELL"
        profit = p.profit
        if p.type == mt5.POSITION_TYPE_BUY:
            pips = round(abs(price - p.price_open) * 10, 1)
        else:
            pips = round(abs(p.price_open - price) * 10, 1)
        duration_sec = (datetime.now() - datetime.fromtimestamp(p.time)).total_seconds()
        duration_min = round(duration_sec / 60, 1)

        # Look up the strategy tag from the original open record so the
        # close inherits it (preserves per-strategy attribution).
        opener_strategy = "default"
        opener_regime = None
        try:
            for _t in load_log(trade_log_file):
                if _t.get("ticket") == ticket and "profit" not in _t:
                    opener_strategy = _t.get("strategy", "default")
                    opener_regime = _t.get("regime")   # inherit the entry regime
                    break
        except Exception:
            pass

        _close_rec = {
            "ts_open": datetime.fromtimestamp(p.time).isoformat(),
            "ts_close": datetime.now().isoformat(),
            "ticket": ticket,
            "signal": side,
            "entry": p.price_open,
            "close": price,
            "sl": p.sl,
            "tp": p.tp,
            "lot": p.volume,
            "profit": profit,
            "pips": pips,
            "duration_min": duration_min,
            "result": "WIN" if profit > 0 else "LOSS" if profit < 0 else "BE",
            "strategy": opener_strategy,
        }
        if opener_regime is not None:        # carry the entry regime onto the close
            _close_rec["regime"] = opener_regime
        save_trade_log(_close_rec, trade_log_file=trade_log_file)
        return res, f"✅ Closed! P/L: ${profit:.2f}"
    return None, f"Err {res.retcode}"


def partial_close_pos(ticket, lot, *, symbol=None, trade_log_file=None):
    """Close PART of a live position (``lot`` < the position's volume). The
    remaining volume stays open under the same ticket; a PARTIAL_TP record is
    booked to the trade log. Used by the P1.5 live-management loop for TP1
    scale-outs. Returns ``(result, message)``.
    """
    from xtrade import symbols
    symbol = symbol or DEFAULTS.symbol
    trade_log_file = trade_log_file or DEFAULTS.trade_log_file
    if not ensure_mt5():
        return None, "MT5 disconnected"
    pos = mt5.positions_get(ticket=ticket)
    if not pos:
        return None, "Not found"
    p = pos[0]
    close_lot = round(min(float(lot), float(p.volume)), 2)
    if close_lot <= 0:
        return None, "Nothing to close"
    is_buy = p.type == mt5.POSITION_TYPE_BUY
    otype = mt5.ORDER_TYPE_SELL if is_buy else mt5.ORDER_TYPE_BUY
    si = mt5.symbol_info(symbol)
    digits = si.digits if si else 2
    tick = mt5.symbol_info_tick(symbol)
    if tick is None:
        return None, "Cannot get tick"
    price = round(tick.bid if is_buy else tick.ask, digits)

    fill_mode = mt5.ORDER_FILLING_IOC
    if si:
        fm = si.filling_mode
        if fm & mt5.SYMBOL_FILLING_FOK:
            fill_mode = mt5.ORDER_FILLING_FOK
        elif fm & mt5.SYMBOL_FILLING_IOC:
            fill_mode = mt5.ORDER_FILLING_IOC
        else:
            fill_mode = mt5.ORDER_FILLING_RETURN

    req = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": symbol,
        "volume": close_lot,
        "type": otype,
        "position": ticket,
        "price": price,
        "deviation": 20,
        "magic": 234000,
        "comment": "WINTERv4_PartialTP",
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": fill_mode,
    }
    res = mt5.order_send(req)
    if res.retcode != mt5.TRADE_RETCODE_DONE:
        return None, f"Partial close error {res.retcode}: {res.comment}"

    direction = 1 if is_buy else -1
    gross = (direction * (price - p.price_open) * close_lot
             * symbols.contract_size(symbol) * symbols.usd_pnl_factor(symbol, price))
    save_trade_log(
        {
            "ts": datetime.now().isoformat(),
            "ticket": ticket,
            "event": "PARTIAL_TP",
            "signal": "BUY" if is_buy else "SELL",
            "entry": p.price_open,
            "close": price,
            "lot": close_lot,
            "profit": round(gross, 2),
            "mode": "LIVE",
            "symbol": symbol,
            "result": "PARTIAL_WIN" if gross > 0 else "PARTIAL_LOSS" if gross < 0 else "PARTIAL_BE",
        },
        trade_log_file=trade_log_file,
    )
    return res, f"✅ [LIVE] Partial close {close_lot}lot of #{ticket} @{price} (P/L ~${gross:+.2f})"


def get_mt5_deal_history(symbol, days=30):
    """Pull MT5 deal history for the past N days."""
    try:
        from_date = datetime.now() - timedelta(days=days)
        to_date = datetime.now()
        deals = mt5.history_deals_get(from_date, to_date, group=f"*{symbol}*")
        if deals is None or len(deals) == 0:
            return []
        results = []
        for d in deals:
            if d.entry == mt5.DEAL_ENTRY_OUT or d.entry == mt5.DEAL_ENTRY_INOUT:
                results.append(
                    {
                        "ticket": d.order,
                        "time": datetime.fromtimestamp(d.time).strftime("%Y-%m-%d %H:%M"),
                        "type": "BUY" if d.type == mt5.DEAL_TYPE_BUY else "SELL",
                        "volume": d.volume,
                        "price": d.price,
                        "profit": d.profit,
                        "commission": d.commission,
                        "swap": d.swap,
                        "net": round(d.profit + d.commission + d.swap, 2),
                        "result": "WIN" if d.profit > 0 else "LOSS" if d.profit < 0 else "BE",
                        "comment": d.comment,
                        "magic": d.magic,
                    }
                )
        return results
    except Exception:
        return []
