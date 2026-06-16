"""Workflow — SimulatedBroker for paper trading.

Provides a callable that matches the signature of
`xtrade.engineering.execution.execute_trade` but never touches the broker.
Instead, fills are recorded to a separate paper log so live and paper PnL
stay distinct, and the kill switch / exposure cap can be exercised against
the paper log without risking capital.

Lifecycle:

  broker = SimulatedBroker()
  res, msg = broker("BUY", entry=4500, sl=4480, tp=4540, lot_size=0.05)
  # ... later ...
  closed, msg = broker.close(res.order, close_price=4530)

The dashboard's "Open Paper Positions" expander uses broker.list_open() and
broker.close() to drive a manual close button. For automated tests / CI use:

  python -m xtrade.workflow.paper_trading list           # show open paper positions
  python -m xtrade.workflow.paper_trading close <ticket> # close one at the current MT5 mid

Risk-gate behavior:

  By default, SimulatedBroker calls check_kill_switch / check_exposure
  against the PAPER log file before recording a fill. That means you can
  prove the kill switch trips end-to-end without sending a real order.
  Pass `skip_risk_checks=True` to bypass (backtests do this; the kill
  switch is asserted separately in those flows).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from xtrade.config import DEFAULTS
from xtrade.engineering.persistence import load_log, save_trade_log
from xtrade.risk.stops import TrailingStopManager


# MT5 OrderSendResult uses retcode 10009 for TRADE_RETCODE_DONE. We mirror that
# so downstream consumers (calc_full_trade_stats, dashboard) can treat paper
# fills uniformly with live fills.
_TRADE_RETCODE_DONE = 10009

# Paper tickets start at 900_000 so they never collide with real MT5 tickets.
_PAPER_TICKET_BASE = 900_000

# Gold contract size: GOLDm# is broker-verified at 1 lot = 1 oz (XM Global).
# Override per-symbol if you trade FX (EURUSD = 100_000).
_DEFAULT_CONTRACT_SIZE = 1.0


@dataclass
class PaperFillResult:
    """Drop-in replacement for `mt5.OrderSendResult` — just the attrs callers read."""
    order: int
    retcode: int = _TRADE_RETCODE_DONE
    comment: str = "paper"
    volume: float = 0.0
    price: float = 0.0


class SimulatedBroker:
    """Stateless-ish broker simulator. Ticket sequence is persisted via the log.

    Attributes:
        paper_log_file: path to the JSON log (defaults to Settings.paper_trade_log_file)
        slippage_pct: percentage applied to the entry price on fill (0.0 = none)
        contract_size: contract multiplier for PnL math (GOLDm#=1.0, EURUSD=100_000)
    """

    def __init__(self, paper_log_file: Optional[str] = None, *,
                 slippage_pct: float = 0.0,
                 contract_size: float = _DEFAULT_CONTRACT_SIZE,
                 spread: float = 0.0,
                 commission_per_lot: float = 0.0,
                 trailing: Optional[TrailingStopManager] = None):
        self.paper_log_file = paper_log_file or DEFAULTS.paper_trade_log_file
        self.slippage_pct = float(slippage_pct)
        self.contract_size = float(contract_size)
        # Transaction-cost model. Both default to 0.0 so cost modeling is opt-in
        # (existing paper/backtest behavior and golden-value tests are unchanged
        # until a caller supplies real broker figures).
        #   spread             — bid/ask spread in PRICE units (e.g. $/oz gold).
        #   commission_per_lot — round-turn commission in account currency / lot.
        self.spread = float(spread)
        self.commission_per_lot = float(commission_per_lot)
        self.total_cost = 0.0  # cumulative transaction cost charged this session
        self._next_ticket = self._next_ticket_from_log()
        # Structure-based trailing stop. Default config: BE at +1R, then
        # ratchet behind swings once the move extends past +1.5R.
        self.trailing = trailing or TrailingStopManager()

    def _next_ticket_from_log(self) -> int:
        try:
            logs = load_log(self.paper_log_file)
            tickets = [
                t.get("ticket", _PAPER_TICKET_BASE - 1)
                for t in logs
                if "ticket" in t
                and t.get("event") not in ("SL_UPDATE", "PARTIAL_TP")
            ]
            return max(tickets, default=_PAPER_TICKET_BASE - 1) + 1
        except Exception:
            return _PAPER_TICKET_BASE

    def _round_turn_cost(self, lot: float) -> float:
        """Transaction cost (account currency) for trading ``lot`` lots.

        Charges the FULL bid/ask spread once over the open→close cycle plus the
        round-turn commission. Spread is in price units, so its dollar cost is
        ``spread × contract_size × lot`` (e.g. $0.32/oz × 1.0 × 1.0 = $0.32 for
        a one-lot/one-ounce round turn; × 0.1 = $0.032 at the 0.1 broker min
        lot). When ``spread`` and ``commission_per_lot`` are
        both 0 (the default) this returns 0 and PnL is unchanged.
        """
        return (self.spread * self.contract_size + self.commission_per_lot) * float(lot)

    # ── callable: matches execute_trade signature ─────────────────────────────

    def __call__(self, signal, entry, sl, tp, lot_size, *,
                  symbol: Optional[str] = None,
                  trade_log_file: Optional[str] = None,
                  skip_risk_checks: bool = False,
                  strategy: Optional[str] = None):
        """Open a paper position. Returns (PaperFillResult, message)."""
        symbol = symbol or DEFAULTS.symbol
        # If the caller didn't override, default to our paper log so kill_switch
        # checks the paper PnL. (LIVE wrapper passes the live trade_log_file
        # explicitly; we ignore it here intentionally — paper trades belong in
        # the paper log.)
        paper_log = self.paper_log_file

        if not skip_risk_checks:
            from xtrade.risk.kill_switch import check_kill_switch, runtime_override_active
            from xtrade.risk.dd_circuit import check_drawdown_circuit
            from xtrade.risk.exposure import check_exposure
            from xtrade.portfolio.compliance import check_compliance

            if runtime_override_active():
                return None, "🚫 Kill switch (paper): runtime override active"

            ok, reason = check_kill_switch(trade_log_file=paper_log)
            if not ok:
                return None, f"🚫 Kill switch (paper): {reason}"

            # Section 2: unrealized-DD circuit. Uses ``entry`` as the
            # snapshot price for floating-PnL evaluation on already-open
            # paper positions (the new order isn't booked yet so it can't
            # contribute to floating PnL).
            dd_verdict = check_drawdown_circuit(
                mode="PAPER", symbol=symbol, broker=self,
                current_price=float(entry),
            )
            if not dd_verdict.allow:
                return None, f"🚫 (paper) {dd_verdict.reason}"

            ok, reason = check_exposure(lot_size, entry, symbol=symbol)
            if not ok:
                return None, f"🚫 Exposure cap (paper): {reason}"

            verdict = check_compliance(symbol, trade_log_file=paper_log)
            if not verdict.allow:
                return None, f"🚫 Compliance (paper, {verdict.rule}): {verdict.reason}"

        # Apply slippage symmetrically (BUY pays the ask = entry + slip)
        slip = float(entry) * self.slippage_pct / 100.0
        if signal == "BUY":
            fill_price = round(float(entry) + slip, 2)
        elif signal == "SELL":
            fill_price = round(float(entry) - slip, 2)
        else:
            return None, f"Unknown signal: {signal!r} (expected BUY or SELL)"

        ticket = self._next_ticket
        self._next_ticket += 1

        record = {
            "ts": datetime.now().isoformat(),
            "ticket": ticket,
            "signal": signal,
            "entry": fill_price,
            "sl": round(float(sl), 2),
            "tp": round(float(tp), 2),
            "lot": float(lot_size),
            "mode": "PAPER",
            "symbol": symbol,
            "strategy": strategy or "default",
        }
        save_trade_log(record, trade_log_file=paper_log)

        try:
            self.trailing.register(
                ticket, side=signal, entry=fill_price,
                initial_sl=float(sl), lot=float(lot_size),
            )
        except ValueError:
            pass

        result = PaperFillResult(order=ticket, volume=float(lot_size), price=fill_price,
                                  comment=f"PAPER {signal}")
        msg = f"✅ [PAPER] Order #{ticket} filled! {signal} {lot_size}lot @{fill_price}"
        return result, msg

    # ── trade management: structure-based trailing stop ──────────────────────

    def manage_trail(self, ticket: int, *, current_price: float,
                      swing_highs: Optional[list] = None,
                      swing_lows: Optional[list] = None,
                      atr: float = 0.0,
                      paper_log_file: Optional[str] = None):
        """Tick the trailing-stop manager and persist any SL change.

        Returns the ``TrailingDecision`` from ``TrailingStopManager.update``.
        If the SL changed, the new value is written to the paper log as
        a fresh record (preserving the open record's ``profit``-less status).
        Callers should invoke this on every M1/M5 tick while the position
        is open. ``swing_highs`` / ``swing_lows`` come from
        ``detect_market_structure`` on the timeframe of choice.
        """
        if self.trailing.state(ticket) is None:
            self._rehydrate_trailing(ticket, paper_log_file)

        decision = self.trailing.update(
            ticket,
            current_price=float(current_price),
            swing_highs=swing_highs,
            swing_lows=swing_lows,
            atr=float(atr),
        )

        log_path = paper_log_file or self.paper_log_file

        if decision.changed:
            save_trade_log(
                {
                    "ts": datetime.now().isoformat(),
                    "ticket": ticket,
                    "event": "SL_UPDATE",
                    "new_sl": decision.new_sl,
                    "r_multiple": decision.r_multiple,
                    "reason": decision.reason,
                },
                trade_log_file=log_path,
            )

        if decision.partial_close_lot > 0:
            self._book_partial(
                ticket=ticket,
                close_price=decision.partial_close_price,
                lot=decision.partial_close_lot,
                r_multiple=decision.r_multiple,
                paper_log_file=log_path,
            )

        return decision

    def _book_partial(self, *, ticket: int, close_price: float, lot: float,
                       r_multiple: float, paper_log_file: str) -> None:
        """Record a partial close (scale-out). Computes PnL on the closed
        fraction and persists it as a ``PARTIAL_TP`` event in the paper log
        so calc_full_trade_stats can pick it up at the end of the run.
        """
        logs = load_log(paper_log_file)
        opener = None
        for entry in logs:
            if entry.get("ticket") == ticket and "entry" in entry and "signal" in entry \
                    and entry.get("event") != "SL_UPDATE" and "profit" not in entry:
                opener = entry
                break
        if opener is None:
            return
        direction = 1 if opener["signal"] == "BUY" else -1
        gross = (direction * (float(close_price) - float(opener["entry"]))
                 * float(lot) * self.contract_size)
        cost = self._round_turn_cost(lot)
        self.total_cost += cost
        record = {
            "ts": datetime.now().isoformat(),
            "ticket": ticket,
            "event": "PARTIAL_TP",
            "signal": opener["signal"],
            "entry": float(opener["entry"]),
            "close": round(float(close_price), 2),
            "lot": float(lot),
            "profit": round(gross - cost, 2),
            "r_multiple": r_multiple,
            "mode": "PAPER",
            "symbol": opener.get("symbol", DEFAULTS.symbol),
            "strategy": opener.get("strategy", "default"),
            "result": "PARTIAL_WIN" if gross > 0 else "PARTIAL_LOSS" if gross < 0 else "PARTIAL_BE",
        }
        save_trade_log(record, trade_log_file=paper_log_file)

    def _rehydrate_trailing(self, ticket: int,
                              paper_log_file: Optional[str] = None) -> None:
        """If the broker was just constructed, rebuild trailing state from log."""
        log_path = paper_log_file or self.paper_log_file
        logs = load_log(log_path)
        latest_sl = None
        opener = None
        for entry in logs:
            if entry.get("ticket") != ticket:
                continue
            if "profit" in entry:
                opener = None
                break
            if entry.get("event") == "SL_UPDATE" and "new_sl" in entry:
                latest_sl = float(entry["new_sl"])
            elif "entry" in entry and "signal" in entry and "sl" in entry:
                opener = entry
        if opener is None:
            return
        try:
            self.trailing.register(
                ticket,
                side=opener["signal"],
                entry=float(opener["entry"]),
                initial_sl=float(opener["sl"]),
            )
            if latest_sl is not None:
                st = self.trailing.state(ticket)
                if st is not None:
                    st.current_sl = latest_sl
                    if st.side == "BUY" and latest_sl >= st.entry:
                        st.moved_to_be = True
                    elif st.side == "SELL" and latest_sl <= st.entry:
                        st.moved_to_be = True
        except (KeyError, ValueError):
            pass

    # ── close ─────────────────────────────────────────────────────────────────

    def close(self, ticket: int, *, close_price: float,
               paper_log_file: Optional[str] = None):
        """Close a paper position by ticket. Returns (closed_record, message).

        `close_price` is the simulated exit. The dashboard should pass the
        current bid/ask; the CLI passes the latest M1 close.
        """
        log_path = paper_log_file or self.paper_log_file
        logs = load_log(log_path)

        open_pos = None
        latest_sl = None
        partial_lot = 0.0
        partial_pnl = 0.0
        for entry in logs:
            if entry.get("ticket") != ticket:
                continue
            if entry.get("event") == "SL_UPDATE" and "new_sl" in entry:
                latest_sl = float(entry["new_sl"])
                continue
            if entry.get("event") == "PARTIAL_TP":
                partial_lot += float(entry.get("lot", 0.0))
                partial_pnl += float(entry.get("profit", 0.0))
                continue
            if "profit" in entry:
                # Already fully closed
                continue
            if "entry" in entry and "signal" in entry:
                open_pos = entry

        if open_pos is None:
            return None, f"Paper position #{ticket} not found or already closed"

        direction = 1 if open_pos["signal"] == "BUY" else -1
        remaining_lot = max(0.0, float(open_pos["lot"]) - partial_lot)
        # partial_pnl is already net of its own transaction cost; charge only the
        # remaining lot's round-turn cost here.
        cost = self._round_turn_cost(remaining_lot)
        self.total_cost += cost
        gross_pnl = (
            direction * (float(close_price) - float(open_pos["entry"]))
            * remaining_lot * self.contract_size
        ) + partial_pnl
        pnl = round(gross_pnl - cost, 2)

        ts_open = open_pos.get("ts", "")
        try:
            duration_min = round(
                (datetime.now() - datetime.fromisoformat(ts_open)).total_seconds() / 60.0, 1
            ) if ts_open else 0.0
        except Exception:
            duration_min = 0.0

        pips = round(abs(float(close_price) - float(open_pos["entry"])) * 10.0, 1)

        effective_sl = latest_sl if latest_sl is not None else open_pos.get("sl")
        closed = {
            "ts_open": ts_open,
            "ts_close": datetime.now().isoformat(),
            "ticket": ticket,
            "signal": open_pos["signal"],
            "entry": open_pos["entry"],
            "close": round(float(close_price), 2),
            "sl": effective_sl,
            "tp": open_pos.get("tp"),
            "lot": open_pos["lot"],
            "profit": pnl,
            "pips": pips,
            "duration_min": duration_min,
            "result": "WIN" if pnl > 0 else "LOSS" if pnl < 0 else "BE",
            "mode": "PAPER",
            "symbol": open_pos.get("symbol", DEFAULTS.symbol),
            "strategy": open_pos.get("strategy", "default"),
        }
        save_trade_log(closed, trade_log_file=log_path)
        self.trailing.forget(ticket)
        return closed, f"✅ [PAPER] Closed #{ticket} @{close_price} P/L: ${pnl:+.2f}"

    # ── inspection ────────────────────────────────────────────────────────────

    def list_open(self, paper_log_file: Optional[str] = None) -> list:
        """Return open paper positions: entries with no matching close record."""
        log_path = paper_log_file or self.paper_log_file
        logs = load_log(log_path)
        # A ticket is "closed" only when its FINAL close record is written
        # (event missing or absent — partial closes carry event=PARTIAL_TP).
        closed_tickets = {
            t.get("ticket") for t in logs
            if "profit" in t and t.get("event") != "PARTIAL_TP"
        }
        return [
            t for t in logs
            if "profit" not in t
            and t.get("event") not in ("SL_UPDATE", "PARTIAL_TP")
            and "entry" in t and "signal" in t
            and t.get("ticket") not in closed_tickets
        ]


# ── CLI ────────────────────────────────────────────────────────────────────────

def _cli():
    import sys
    args = sys.argv[1:]
    broker = SimulatedBroker()

    if not args or args[0] in ("-h", "--help", "help"):
        print("Usage:")
        print("  python -m xtrade.workflow.paper_trading list")
        print("  python -m xtrade.workflow.paper_trading close <ticket> [<close_price>]")
        print("  python -m xtrade.workflow.paper_trading open <BUY|SELL> <entry> <sl> <tp> <lot>")
        return

    cmd = args[0]
    if cmd == "list":
        positions = broker.list_open()
        if not positions:
            print("(no open paper positions)")
            return
        for p in positions:
            print(f"  #{p['ticket']:>6}  {p['signal']:4}  {p['lot']:>5} lot  "
                  f"entry={p['entry']:>10}  sl={p.get('sl', '—'):>10}  tp={p.get('tp', '—'):>10}  "
                  f"ts={p.get('ts', '')}")
        return

    if cmd == "close":
        if len(args) < 2:
            print("close needs a ticket: python -m xtrade.workflow.paper_trading close 900000 [4530.0]")
            sys.exit(1)
        ticket = int(args[1])
        if len(args) >= 3:
            close_price = float(args[2])
        else:
            # Fetch current price from MT5
            from xtrade.engineering.mt5_client import get_ohlcv, TF_MAP
            df = get_ohlcv(DEFAULTS.symbol, TF_MAP["M1"], 5)
            close_price = round(float(df["close"].iloc[-1]), 2) if df is not None else 0.0
            print(f"(using current M1 close: {close_price})")
        closed, msg = broker.close(ticket, close_price=close_price)
        print(msg)
        return

    if cmd == "open":
        if len(args) < 6:
            print("open needs: <BUY|SELL> <entry> <sl> <tp> <lot>")
            sys.exit(1)
        res, msg = broker(args[1], float(args[2]), float(args[3]),
                           float(args[4]), float(args[5]),
                           skip_risk_checks=True)
        print(msg)
        return

    print(f"unknown command: {cmd}")
    sys.exit(1)


if __name__ == "__main__":
    _cli()
