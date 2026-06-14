"""Risk team — trade performance metrics.

Win Rate, Profit Factor, Expectancy, Sharpe, Max Drawdown, consecutive streaks.
Consumes the trade log via engineering.persistence.load_log, optionally merged
with raw MT5 deals.
"""
from __future__ import annotations

import statistics

from xtrade.engineering.persistence import load_log


def calc_full_trade_stats(trade_log_file, mt5_deals=None, *, strategy_filter=None):
    """Compute full trade statistics from log + (optionally) MT5 deals.

    Pass `strategy_filter="<name>"` to scope stats to one tagged strategy. The
    default `None` aggregates across every strategy (and untagged historical
    trades, which carry the "default" label).
    """
    logs = load_log(trade_log_file)
    closed_trades = [t for t in logs if "profit" in t]

    if mt5_deals:
        existing_tickets = {t.get("ticket", 0) for t in closed_trades}
        for d in mt5_deals:
            if d["ticket"] not in existing_tickets:
                closed_trades.append(d)

    if strategy_filter is not None:
        closed_trades = [t for t in closed_trades
                          if t.get("strategy", "default") == strategy_filter]

    if not closed_trades:
        return {
            "total": 0, "wins": 0, "losses": 0, "be": 0,
            "win_rate": 0, "loss_rate": 0,
            "total_profit": 0, "total_loss": 0, "net_pnl": 0,
            "avg_win": 0, "avg_loss": 0, "largest_win": 0, "largest_loss": 0,
            "profit_factor": 0, "expectancy": 0, "avg_rr": 0,
            "max_drawdown": 0, "max_consecutive_wins": 0, "max_consecutive_losses": 0,
            "avg_duration": 0, "sharpe": 0, "trades": [],
        }

    wins = [t for t in closed_trades if t.get("profit", 0) > 0]
    losses = [t for t in closed_trades if t.get("profit", 0) < 0]
    be_trades = [t for t in closed_trades if t.get("profit", 0) == 0]
    total = len(closed_trades)
    win_count = len(wins)
    loss_count = len(losses)

    win_amounts = [t["profit"] for t in wins]
    loss_amounts = [abs(t["profit"]) for t in losses]
    total_profit = sum(win_amounts) if win_amounts else 0
    total_loss = sum(loss_amounts) if loss_amounts else 0
    net_pnl = total_profit - total_loss

    avg_win = total_profit / win_count if win_count > 0 else 0
    avg_loss = total_loss / loss_count if loss_count > 0 else 0
    largest_win = max(win_amounts) if win_amounts else 0
    largest_loss = max(loss_amounts) if loss_amounts else 0

    win_rate = round(win_count / total * 100, 1) if total > 0 else 0
    loss_rate = round(loss_count / total * 100, 1) if total > 0 else 0

    pf = round(total_profit / total_loss, 2) if total_loss > 0 else 99.0

    wr = win_count / total if total > 0 else 0
    lr = loss_count / total if total > 0 else 0
    expectancy = round(wr * avg_win - lr * avg_loss, 2)

    avg_rr = round(avg_win / avg_loss, 2) if avg_loss > 0 else 0

    equity = [0]
    for t in closed_trades:
        equity.append(equity[-1] + t.get("profit", 0))
    peak = equity[0]; dd = 0
    for e in equity:
        if e > peak: peak = e
        if peak - e > dd: dd = peak - e
    max_dd = round(dd, 2)

    max_con_w = max_con_l = con_w = con_l = 0
    for t in closed_trades:
        if t.get("profit", 0) > 0:
            con_w += 1; con_l = 0
            if con_w > max_con_w: max_con_w = con_w
        elif t.get("profit", 0) < 0:
            con_l += 1; con_w = 0
            if con_l > max_con_l: max_con_l = con_l
        else:
            con_w = 0; con_l = 0

    durations = [t.get("duration_min", 0) for t in closed_trades if "duration_min" in t]
    avg_dur = round(sum(durations) / len(durations), 1) if durations else 0

    profits_list = [t.get("profit", 0) for t in closed_trades]
    if len(profits_list) >= 3:
        avg_r = statistics.mean(profits_list)
        std_r = statistics.stdev(profits_list)
        sharpe = round(avg_r / std_r * (252 ** 0.5), 2) if std_r > 0 else 0
    else:
        sharpe = 0

    return {
        "total": total, "wins": win_count, "losses": loss_count, "be": len(be_trades),
        "win_rate": win_rate, "loss_rate": loss_rate,
        "total_profit": round(total_profit, 2), "total_loss": round(total_loss, 2),
        "net_pnl": round(net_pnl, 2),
        "avg_win": round(avg_win, 2), "avg_loss": round(avg_loss, 2),
        "largest_win": round(largest_win, 2), "largest_loss": round(largest_loss, 2),
        "profit_factor": pf, "expectancy": expectancy, "avg_rr": avg_rr,
        "max_drawdown": max_dd,
        "max_consecutive_wins": max_con_w, "max_consecutive_losses": max_con_l,
        "avg_duration": avg_dur, "sharpe": sharpe,
        "trades": closed_trades[-50:],
    }


def calc_per_strategy_stats(trade_log_file, mt5_deals=None) -> dict:
    """Split `calc_full_trade_stats` by strategy tag.

    Returns ``{strategy_name: stats_dict, ...}`` containing one entry per
    strategy that has at least one closed trade in the log. Pre-tagging
    historical trades count as ``"default"``.
    """
    logs = load_log(trade_log_file)
    closed = [t for t in logs if "profit" in t]
    if mt5_deals:
        existing_tickets = {t.get("ticket", 0) for t in closed}
        for d in mt5_deals:
            if d["ticket"] not in existing_tickets:
                closed.append(d)

    strategies = sorted({t.get("strategy", "default") for t in closed})
    return {
        s: calc_full_trade_stats(trade_log_file, mt5_deals, strategy_filter=s)
        for s in strategies
    }
