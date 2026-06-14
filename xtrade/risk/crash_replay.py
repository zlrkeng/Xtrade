"""Risk team — Stage 7+ gap fill: replay the strategy through named historical crises.

Each named window is a (from_date, to_date) tuple covering the days where the
event materially moved price. Backtester runs walk-forward through the
window using `xtrade.quant.backtest(date_range=...)` and reports the same
stats as a normal backtest.

Useful for: "how would today's signal logic have done during COVID March 2020?"
or "what's the max drawdown my SL settings would have eaten in the 2022 UK
LDI crisis?"

Caveats:

  * Broker data availability varies. Your MT5 connection may not have data
    older than ~5 years. The backtester raises ``RuntimeError`` with a
    clear "broker may not have data going back that far" message if the
    requested range is unavailable.

  * Each named window covers roughly the event horizon — extend the
    `to_date` if you want post-event recovery action too.

  * These windows were calibrated for gold. Adjust the date bounds for
    other instruments (equity flash crashes happen on different days).

CLI:
    python -m xtrade.risk.crash_replay list                       # show all windows
    python -m xtrade.risk.crash_replay covid_march_2020            # replay one
    python -m xtrade.risk.crash_replay covid_march_2020 --symbol XAUUSD
    python -m xtrade.risk.crash_replay all                         # replay every available window
"""
from __future__ import annotations

import sys
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from xtrade.config import DEFAULTS, Settings
from xtrade.quant.backtest import BacktestResult, backtest


# (from_date, to_date) UTC bounds. Each window captures the heart of the event.
# Extend `to_date` later if you want recovery / aftermath coverage.
NAMED_CRASHES = {
    "covid_march_2020": (
        datetime(2020, 2, 24),
        datetime(2020, 4, 30),
        "COVID-19 panic and recovery. VIX 80+, gold +20%.",
    ),
    "russia_invasion_feb_2022": (
        datetime(2022, 2, 21),
        datetime(2022, 3, 11),
        "Russian invasion of Ukraine; gold +14% in 14 days.",
    ),
    "ldi_oct_2022": (
        datetime(2022, 9, 23),
        datetime(2022, 10, 14),
        "UK LDI / pension crisis; gilt yields blew out, gold whipsawed.",
    ),
    "svb_march_2023": (
        datetime(2023, 3, 8),
        datetime(2023, 3, 24),
        "Silicon Valley Bank collapse; gold +9% in 2 weeks.",
    ),
    "yen_intervention_oct_2024": (
        datetime(2024, 10, 28),
        datetime(2024, 11, 8),
        "BoJ FX intervention; gold reversed sharply.",
    ),
    "iran_israel_apr_2024": (
        datetime(2024, 4, 8),
        datetime(2024, 4, 22),
        "Iran-Israel direct strikes; gold spiked to new ATH.",
    ),
    "election_nov_2024": (
        datetime(2024, 10, 28),
        datetime(2024, 11, 12),
        "US election week; sharp dollar move, gold sold off.",
    ),
}


@dataclass
class CrashReplayResult:
    """Aggregate output of a named crash-replay run."""
    name: str
    description: str
    from_date: datetime
    to_date: datetime
    symbol: str
    available: bool
    error: Optional[str]
    backtest: Optional[BacktestResult]

    def summary_line(self) -> str:
        if not self.available:
            return f"  {self.name:<26} UNAVAILABLE — {self.error}"
        s = self.backtest.stats
        bars = self.backtest.bars_tested
        if bars == 0:
            return (f"  {self.name:<26} NO DATA (0 bars from broker in this date range)")
        return (f"  {self.name:<26} "
                f"bars={bars:>4}  "
                f"trades={s['total']:>3}  "
                f"WR={s['win_rate']:>5.1f}%  "
                f"PF={s['profit_factor']:>5}  "
                f"net=${s['net_pnl']:>9,.0f}  "
                f"MaxDD=${s['max_drawdown']:>9,.0f}")


def crash_replay(name: str,
                  symbol: Optional[str] = None,
                  settings: Optional[Settings] = None,
                  **bt_kwargs) -> CrashReplayResult:
    """Run the backtester through one named historical window.

    `name` must be a key of `NAMED_CRASHES`. Extra kwargs (sl_atr_mult,
    tp_atr_mult, min_confidence, lot_size, max_holdtime_bars, verbose) flow
    through to `backtest()`.

    Returns CrashReplayResult with `available=False` and an error message if
    the broker doesn't have data going back that far. Doesn't raise; one bad
    window won't crash a "replay all" sweep.
    """
    if name not in NAMED_CRASHES:
        raise ValueError(f"Unknown crash window: {name!r}. "
                          f"Available: {list(NAMED_CRASHES)}")
    from_date, to_date, description = NAMED_CRASHES[name]
    settings = settings or DEFAULTS
    symbol = symbol or settings.symbol

    try:
        bt = backtest(
            symbol=symbol, settings=settings,
            date_range=(from_date, to_date),
            **bt_kwargs,
        )
        return CrashReplayResult(
            name=name, description=description,
            from_date=from_date, to_date=to_date, symbol=symbol,
            available=True, error=None, backtest=bt,
        )
    except RuntimeError as exc:
        return CrashReplayResult(
            name=name, description=description,
            from_date=from_date, to_date=to_date, symbol=symbol,
            available=False, error=str(exc), backtest=None,
        )


def replay_all(symbol: Optional[str] = None,
                settings: Optional[Settings] = None,
                **bt_kwargs) -> dict:
    """Run every named window and return {name: CrashReplayResult}.

    Windows the broker can't serve return CrashReplayResult(available=False).
    """
    return {name: crash_replay(name, symbol=symbol, settings=settings, **bt_kwargs)
            for name in NAMED_CRASHES}


# ─── CLI ──────────────────────────────────────────────────────────────────────

def _cli():
    import argparse
    p = argparse.ArgumentParser(
        prog="python -m xtrade.risk.crash_replay",
        description="Replay the strategy through named historical crisis windows.",
    )
    p.add_argument("window", nargs="?", default="list",
                    help="Named window key, 'list', or 'all'. Default: list.")
    p.add_argument("--symbol", default=None, help="Override DEFAULTS.symbol")
    p.add_argument("--min-conf", type=int, default=65)
    p.add_argument("--sl", type=float, default=1.5)
    p.add_argument("--tp", type=float, default=3.0)
    p.add_argument("--lot", type=float, default=0.05)
    p.add_argument("--hold", type=int, default=80)
    args = p.parse_args()

    bt_kwargs = dict(
        min_confidence=args.min_conf,
        sl_atr_mult=args.sl, tp_atr_mult=args.tp,
        max_holdtime_bars=args.hold, lot_size=args.lot,
    )

    if args.window == "list":
        print(f"{len(NAMED_CRASHES)} named windows:")
        for name, (f, t, desc) in NAMED_CRASHES.items():
            print(f"  {name:<26} {f.date()} -> {t.date()}   {desc}")
        return 0

    if args.window == "all":
        print(f"Replaying all {len(NAMED_CRASHES)} windows on "
              f"{args.symbol or DEFAULTS.symbol} ...")
        results = replay_all(symbol=args.symbol, **bt_kwargs)
        print("")
        for name, r in results.items():
            print(r.summary_line())
        # Aggregate stats: net PnL across all available windows
        available = [r for r in results.values() if r.available]
        if available:
            agg_pnl = sum(r.backtest.stats["net_pnl"] for r in available)
            agg_trades = sum(r.backtest.stats["total"] for r in available)
            agg_dd = max((r.backtest.stats["max_drawdown"] for r in available), default=0)
            print("")
            print(f"  AGGREGATE ({len(available)} of {len(results)} windows)")
            print(f"    total trades: {agg_trades}")
            print(f"    net PnL    : ${agg_pnl:,.0f}")
            print(f"    worst MaxDD: ${agg_dd:,.0f}")
        return 0

    # Single named window
    if args.window not in NAMED_CRASHES:
        print(f"Unknown window: {args.window!r}. Try 'list' for available names.",
              file=sys.stderr)
        return 1
    print(f"Replaying {args.window!r} on {args.symbol or DEFAULTS.symbol} "
          f"({NAMED_CRASHES[args.window][2]})")
    result = crash_replay(args.window, symbol=args.symbol, **bt_kwargs)
    if not result.available:
        print(f"  UNAVAILABLE: {result.error}", file=sys.stderr)
        return 2
    s = result.backtest.stats
    print("")
    print(f"  Window       : {result.from_date.date()} -> {result.to_date.date()}")
    print(f"  Bars tested  : {result.backtest.bars_tested}")
    print(f"  Bars skipped : {result.backtest.bars_skipped}")
    print(f"  Total trades : {s['total']}  (W:{s['wins']} / L:{s['losses']} / BE:{s['be']})")
    print(f"  Win rate     : {s['win_rate']:.1f}%")
    print(f"  Net PnL      : ${s['net_pnl']:,.2f}")
    print(f"  Profit factor: {s['profit_factor']}")
    print(f"  Expectancy   : ${s['expectancy']:,.2f}/trade")
    print(f"  Sharpe       : {s['sharpe']}")
    print(f"  Max DD       : ${s['max_drawdown']:,.2f}")
    print(f"  Avg win/loss : ${s['avg_win']:,.2f} / ${s['avg_loss']:,.2f}")
    print(f"  Max consec   : {s['max_consecutive_wins']}W / {s['max_consecutive_losses']}L")
    return 0


if __name__ == "__main__":
    sys.exit(_cli())
