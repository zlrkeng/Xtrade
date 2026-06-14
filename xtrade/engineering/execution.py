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
                   skip_risk_checks=False, strategy=None):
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
        from xtrade.risk.kill_switch import check_kill_switch, runtime_override_active
        from xtrade.risk.dd_circuit import check_drawdown_circuit
        from xtrade.risk.exposure import check_exposure
        from xtrade.portfolio.compliance import check_compliance

        # 1. Runtime / persistent force-flat override
        if runtime_override_active():
            return None, "🚫 Kill switch: runtime override active (force_flat called)"

        # 2. Realized-PnL kill switch (daily loss, consec losses)
        ok, reason = check_kill_switch(trade_log_file=trade_log_file)
        if not ok:
            return None, f"🚫 Kill switch: {reason}"

        # 3. Unrealized-DD circuit breaker (Section 2)
        dd_verdict = check_drawdown_circuit(mode="LIVE", symbol=symbol)
        if not dd_verdict.allow:
            return None, f"🚫 {dd_verdict.reason}"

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
    save_trade_log(
        {
            "ts": datetime.now().isoformat(),
            "ticket": res.order,
            "signal": signal,
            "entry": price,
            "sl": sl,
            "tp": tp,
            "lot": lot_size,
            "strategy": strategy or "default",
        },
        trade_log_file=trade_log_file,
    )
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
        try:
            for _t in load_log(trade_log_file):
                if _t.get("ticket") == ticket and "profit" not in _t:
                    opener_strategy = _t.get("strategy", "default")
                    break
        except Exception:
            pass

        save_trade_log(
            {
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
            },
            trade_log_file=trade_log_file,
        )
        return res, f"✅ Closed! P/L: ${profit:.2f}"
    return None, f"Err {res.retcode}"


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
