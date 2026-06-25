"""run_backtest — headless CLI: adapter → strategy → engine → tearsheet.

Same code path as ``development/tradingsystem.ipynb`` (imports the same ``src``
library), so notebook and CLI produce identical results. Example:

    python run_backtesting_engine/run_backtest.py --symbol AAPL \
        --start 2023-01-01 --end 2026-04-01 --fees 0.0005 --slippage 0.0005
"""
from __future__ import annotations

import argparse
import os
import sys

# Make `src` importable even if the package isn't pip-installed.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import src.strategies as S  # noqa: E402  (registers strategies)
from src.data.mt5_csv_adapter import MT5CsvAdapter  # noqa: E402
from src.data.openbb_adapter import OpenBBAdapter  # noqa: E402
from src.engine import backtester as bt  # noqa: E402
from src.engine.config import BacktestConfig  # noqa: E402
from src.reporting import tearsheet as ts  # noqa: E402


def _source(name: str):
    return {"openbb": OpenBBAdapter, "mt5csv": MT5CsvAdapter}[name]()


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Headless KAMA+BB backtest runner.")
    p.add_argument("--symbol", default="AAPL")
    p.add_argument("--start", default="2023-01-01")
    p.add_argument("--end", default="2026-04-01")
    p.add_argument("--timeframe", default="D1")
    p.add_argument("--source", choices=["openbb", "mt5csv"], default="openbb")
    p.add_argument("--strategy", default="kama_bbands_v1")
    p.add_argument("--nbdev", type=float, default=None, help="override bb_nbdev")
    p.add_argument("--fees", type=float, default=0.0, help="commission fraction")
    p.add_argument("--slippage", type=float, default=0.0)
    p.add_argument("--out-dir", default="reports")
    p.add_argument("--no-report", action="store_true", help="skip HTML tearsheet")
    args = p.parse_args(argv)

    df = _source(args.source).get_ohlcv(args.symbol, args.start, args.end, args.timeframe)
    if df is None or len(df) == 0:
        print(f"[run_backtest] no data for {args.symbol} {args.start}..{args.end}")
        return 1

    params = {} if args.nbdev is None else {"bb_nbdev": args.nbdev}
    strat = S.build_strategy(args.strategy, params)
    sigs = strat.generate_signals(df)
    cfg = BacktestConfig.with_costs(fees=args.fees, slippage=args.slippage)
    pf = bt.run(df, sigs, cfg)

    s = bt.summary(pf)
    print(f"\n=== {args.strategy} | {args.symbol} {args.start}..{args.end} "
          f"({len(df)} bars) ===")
    print(f"  resolved params : {strat.params}")
    print(f"  costs           : fees={args.fees} slippage={args.slippage}")
    print(f"  entries/exits   : {int(sigs.entries.sum())}/{int(sigs.exits.sum())} "
          f"| closed trades: {s['n_trades']}")
    print(f"  END VALUE       : {s['end_value']:.2f}  "
          f"(return {s['total_return_pct']:.2f}%)")

    bench = ts.buy_hold_returns(df)
    print(ts.format_metrics(ts.key_metrics(pf, benchmark_returns=bench)))

    if not args.no_report:
        out = ts.build_tearsheet(
            pf, df, benchmark_returns=bench, out_dir=args.out_dir,
            title=f"{args.strategy} — {args.symbol}",
            filename=f"{args.strategy}_{args.symbol}.html",
        )
        print(f"\n  tearsheet -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
