"""Small-account tier stress test — 5-year backtest across starting balances.

Drives the canonical :func:`xtrade.quant.backtest.backtest` engine over a
multi-year window for several starting balances (default $100 / $200 / $300 /
$500) and prints a clean per-tier summary of **Win rate**, **realized Avg R:R**
and **Max Drawdown** so you can judge the risk of ruin on undercapitalized
accounts.

Why this exists
---------------
* It does **not** reimplement the strategy. It calls the same ``backtest()``
  the dashboard/tests use, so the numbers can't drift from production logic.
* The strategy trades **H4 signals off daily pivots** — there is no pure-daily
  edge. This tool fetches 5y of H4 (the signal frame) plus the daily history
  the engine needs for pivots/ADR/probabilities, exactly as live does.
* It uses the engine's ``date_range=`` path (``copy_rates_range``) rather than
  ``copy_rates_from_pos``. On this broker/terminal the position-based fetch
  cold-starts empty for GOLDm#, while the range fetch reliably pulls history.
* The four tiers are passed to ``backtest()`` as plain ``account_balance``
  floats, which feed position sizing only — they do **not** construct a
  ``Settings``, so the ~$43 capital floor (``CapitalFloorError``) does not
  block sub-floor accounts here. That is deliberate: the whole point is to
  measure what happens *below* the viable floor.

Sizing note (why small tiers can look identical)
------------------------------------------------
Lot size is risk-based, but clamps at the broker minimum **0.1 lot** (GOLDm#
``volume_min``). Below ~$270 the risk-% budget already wants less than 0.1 lot,
so every small account trades the *same* absolute size and takes the *same*
dollar drawdown — which is a larger *percentage* of a smaller balance. Under
the broker-verified 1.0/0.1 spec that worst-case DD is only ~$10.73, so every
tier $100+ still holds the 35% KPI.

The live system adds an unrealized-drawdown circuit breaker
(``xtrade.risk.dd_circuit``, halt@30% / flatten@33% of peak equity) that this
backtest does NOT model — so live downside is capped earlier than the figures
below. The broker min-lot floor, however, is real in both.

Modes
-----
    baseline  raw signal, no filters
    lean      regime spine only — the one filter the ablation proved improves
              the edge (DD 75->50%, PF 1.43->2.06); drops the 6 dead/negative ones
    upgraded  all 7 production filters
    both      baseline + upgraded        all  baseline + lean + upgraded

Independent risk overlays (layer onto any mode):
    --dd-circuit     model the live drawdown breaker (halt@30%/flatten@33%)
    --skip-subfloor  capital-adequacy guard: skip trades the account is too
                     small to size above the 0.1 broker min-lot

CLI
---
    python -m tools.run_tier_backtest --mode all                       # compare baseline/lean/upgraded
    python -m tools.run_tier_backtest --mode lean --dd-circuit         # regime spine + circuit
    python -m tools.run_tier_backtest --mode lean --skip-subfloor      # + capital-adequacy guard
    python -m tools.run_tier_backtest --timeframe H1 --hold 320 --ablation   # H1 kill-zone test
    python -m tools.run_tier_backtest --ablation --ablation-balance 500       # per-filter ablation

Run it from the repo root (C:\\Xtrade) with a running MetaTrader 5 terminal.
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys

from xtrade.config import DEFAULTS
from xtrade.engineering.mt5_client import ensure_mt5, get_daily_ohlcv_range
from xtrade.quant.backtest import backtest, BacktestResult

# Force UTF-8 stdout so the table glyphs print on legacy consoles (cp874 etc.).
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass


DEFAULT_TIERS = [100.0, 200.0, 300.0, 500.0]

# The 7 production filters, toggled together for "upgraded" mode. Mirrors
# xtrade.quant.backtest._ALL_FILTER_FLAGS.
_ALL_FILTERS = {
    "use_regime_filter": True,
    "use_volume_veto": True,
    "use_trailing_stop": True,
    "use_htf_filter": True,
    "use_asym_sizing": True,
    "use_partial_tp": True,
    "use_kill_zone": True,
}

# Filter flags in ablation order. The first four are ENTRY filters (they
# reject trades, so they move trade count); the last three are EXIT/SIZING
# filters (they reshape win%/R:R/drawdown but leave trade count ~unchanged).
ABLATION_FILTERS = [
    "use_kill_zone",      # entry — session gate (suspected dominant volume killer)
    "use_htf_filter",     # entry — D1 confluence
    "use_regime_filter",  # entry — volatility-regime confidence bump
    "use_volume_veto",    # entry — volume-divergence veto
    "use_trailing_stop",  # exit  — break-even + trail
    "use_partial_tp",     # exit  — bank half at 1R
    "use_asym_sizing",    # sizing — cut size after consecutive losses
]
_ENTRY_FILTERS = set(ABLATION_FILTERS[:4])

# Mandated firm KPI: Max Drawdown must stay at or below this.
KPI_MAX_DD_PCT = 35.0


def _rr(stats: dict) -> float:
    """Realized reward:risk = avg_win / avg_loss (0 if no losing trades)."""
    return (stats["avg_win"] / stats["avg_loss"]) if stats.get("avg_loss") else 0.0


def _verdict(dd_pct: float) -> str:
    """Risk-of-ruin classification from max-drawdown percentage."""
    if dd_pct >= 100.0:
        return "RUIN"          # account blown — drawdown exceeded the balance
    if dd_pct > KPI_MAX_DD_PCT:
        return "BREACH"        # exceeded the 35% MaxDD KPI
    return "OK"


def _warm_up_history(symbol: str, years: int):
    """Ensure MT5 is up and force a history download for the window.

    Returns ``(from_date, to_date, actual_start, actual_end)`` — the requested
    window plus the span the broker actually returned — so the caller can
    report the true coverage. Raises RuntimeError on a hard failure.
    """
    if not ensure_mt5():
        raise RuntimeError(
            "MetaTrader 5 is not reachable. Start the MT5 terminal and log in, "
            "then retry."
        )
    to_date = dt.datetime.now()
    from_date = to_date - dt.timedelta(days=int(round(365.25 * years)) + 30)

    # copy_rates_range triggers the server-side history pull; retry a few times
    # to ride out the GOLDm# cold-start where the first call returns nothing.
    df_d = None
    for _ in range(8):
        df_d = get_daily_ohlcv_range(symbol, from_date, to_date)
        if df_d is not None and len(df_d) > 30:
            break
    if df_d is None or len(df_d) <= 30:
        raise RuntimeError(
            f"No usable daily history for {symbol} over ~{years}y. The symbol "
            f"may be wrong for this broker (this terminal exposes GOLDm#, not "
            f"XAUUSD) or the terminal has not synced. Check the symbol in "
            f"Market Watch and retry."
        )
    actual_start = df_d["time"].iloc[0].to_pydatetime()
    actual_end = df_d["time"].iloc[-1].to_pydatetime()
    return from_date, to_date, actual_start, actual_end


# Mode -> entry/exit filter set. "lean" keeps ONLY the regime filter — the one
# filter the ablation proved improves the edge (DD 75->50%, PF 1.43->2.06) —
# and drops the six that are inert or net-negative. The dd-circuit and
# sub-floor guard are layered on independently via --dd-circuit / --skip-subfloor.
_FILTERS_FOR_MODE = {
    "baseline": {},                              # raw signal, no filters
    "lean": {"use_regime_filter": True},         # regime spine only
    "upgraded": dict(_ALL_FILTERS),              # all 7 production filters
}


def _base_kwargs(*, timeframe, hold, kz_start, kz_end,
                 dd_circuit, skip_subfloor, spread=0.0, commission=0.0) -> dict:
    """Shared backtest kwargs that are orthogonal to the filter mode."""
    kw = dict(
        timeframe=timeframe,
        kill_zone_start_utc=kz_start,
        kill_zone_end_utc=kz_end,
        use_dd_circuit=dd_circuit,
        skip_below_min_lot=skip_subfloor,
        spread=spread,
        commission_per_lot=commission,
    )
    if hold is not None:
        kw["max_holdtime_bars"] = hold
    return kw


def _run_tier(symbol, date_range, balance, *, mode, risk, sl, tp, min_conf,
              extra=None) -> BacktestResult:
    kwargs = dict(
        symbol=symbol,
        date_range=date_range,
        account_balance=balance,
        risk_percent=risk,
        sl_atr_mult=sl,
        tp_atr_mult=tp,
        min_confidence=min_conf,
    )
    kwargs.update(extra or {})
    kwargs.update(_FILTERS_FOR_MODE.get(mode, {}))
    return backtest(**kwargs)


def _print_table(title: str, rows: list[tuple[float, BacktestResult]]) -> None:
    print(f"\n{title}")
    print("=" * 78)
    print(f"{'Tier':>7} | {'Trades':>6} | {'Win%':>6} | {'Avg R:R':>7} | "
          f"{'MaxDD $':>9} | {'MaxDD %':>8} | {'Return%':>8} | Verdict")
    print("-" * 78)
    for bal, res in rows:
        s = res.stats
        dd_pct = s.get("max_drawdown_pct", 0.0)
        print(f"${int(bal):>6} | {s['total']:>6} | {s['win_rate']:>5.1f}% | "
              f"{_rr(s):>7.2f} | {s['max_drawdown']:>9.2f} | {dd_pct:>7.1f}% | "
              f"{s.get('return_pct', 0.0):>+7.1f}% | {_verdict(dd_pct)}")
    print("=" * 78)
    # Transaction-cost footer — only when costs are charged.
    if any(r.stats.get("total_cost") for _, r in rows):
        print("  transaction cost (spread + commission, charged in PnL above):")
        for bal, res in rows:
            s = res.stats
            tc = s.get("total_cost", 0.0)
            drag = (tc / s["starting_balance"] * 100.0) if s.get("starting_balance") else 0.0
            per = (tc / s["total"]) if s.get("total") else 0.0
            print(f"    ${int(bal):>5}: total ${tc:>8.2f}  ({drag:>4.1f}% of balance, "
                  f"${per:.2f}/trade over {s['total']} trades)")
    # Risk-feature telemetry footer — only when dd-circuit or sub-floor fired.
    fired = any(
        r.filters_telemetry.get(k) for _, r in rows
        for k in ("dd_halt_blocks", "dd_flatten_events", "subfloor_skips")
    )
    if fired:
        print("  risk-features (dd-circuit halt/flatten · sub-floor skips):")
        for bal, res in rows:
            t = res.filters_telemetry
            print(f"    ${int(bal):>5}: halt-blocks {t.get('dd_halt_blocks', 0):>4} | "
                  f"flatten {t.get('dd_flatten_events', 0):>3} | "
                  f"sub-floor skips {t.get('subfloor_skips', 0):>4}")


def _print_risk_notes(rows: list[tuple[float, BacktestResult]]) -> None:
    breached = [int(b) for b, r in rows
                if r.stats.get("max_drawdown_pct", 0) > KPI_MAX_DD_PCT]
    ruined = [int(b) for b, r in rows
              if r.stats.get("max_drawdown_pct", 0) >= 100.0]
    print("\nRisk-of-ruin read-out")
    print("-" * 78)
    if ruined:
        print(f"  RUIN     : {ruined}  — modeled drawdown met/exceeded the "
              f"starting balance.")
    if breached:
        print(f"  KPI BREACH: {breached}  — exceeded the {KPI_MAX_DD_PCT:.0f}% "
              f"Max-Drawdown KPI.")
    if not breached:
        print(f"  All tiers held Max Drawdown <= {KPI_MAX_DD_PCT:.0f}%.")
    print(f"  Capital floor (engine): min viable balance ~"
          f"${DEFAULTS.min_viable_balance():.0f} "
          f"(broker min-lot {DEFAULTS.broker_min_lot:g} fixes worst-case DD ~"
          f"${DEFAULTS.empirical_worst_dd_dollars:.0f}).")
    dd_modeled = any(r.filters_telemetry.get("use_dd_circuit") for _, r in rows)
    if dd_modeled:
        print("  DD circuit MODELED above (halt@30% / flatten@33%). Note: on a "
              "min-lot account it mainly freezes trading after a realized "
              "losing streak — it does not shrink the max drawdown and forgoes "
              "recovery. It is a capital-preservation backstop, not a DD fix.")
    else:
        print("  Not modeled here: the live unrealized-DD circuit breaker "
              "(halt@30% / flatten@33% of peak equity). Add --dd-circuit to "
              "model it (it freezes, not fixes, the min-lot drawdown).")


def _run_config(symbol, date_range, balance, flags, *,
                risk, sl, tp, min_conf, extra=None) -> BacktestResult:
    """Run one backtest with an explicit filter-flag dict."""
    kwargs = dict(
        symbol=symbol, date_range=date_range, account_balance=balance,
        risk_percent=risk, sl_atr_mult=sl, tp_atr_mult=tp,
        min_confidence=min_conf,
    )
    kwargs.update(extra or {})
    kwargs.update(flags)
    return backtest(**kwargs)


def _run_ablation(symbol, date_range, balance, *, risk, sl, tp, min_conf,
                  extra=None):
    """Run baseline, each of the 7 filters alone, and all-on; print the report.

    Isolates each filter's marginal effect on trade volume and edge so you can
    tell genuine volume-killers and edge-improvers apart from redundant or
    counterproductive filters.
    """
    configs = [("baseline (0 filters)", {})]
    configs += [(f, {f: True}) for f in ABLATION_FILTERS]
    configs.append(("ALL 7 filters", dict.fromkeys(ABLATION_FILTERS, True)))

    rows: list[tuple[str, BacktestResult]] = []
    for name, flags in configs:
        print(f"  [ablation] {name} ...", flush=True)
        rows.append((name, _run_config(
            symbol, date_range, balance, flags,
            risk=risk, sl=sl, tp=tp, min_conf=min_conf, extra=extra,
        )))

    base = rows[0][1].stats
    base_total = base["total"]

    print(f"\nPER-FILTER ABLATION — ${int(balance)} account, each filter alone")
    print("=" * 104)
    print(f"{'Config':>21} | {'Trd':>4} | {'vsBase':>6} | {'Win%':>5} | "
          f"{'R:R':>5} | {'PF':>5} | {'Exp$':>7} | {'NetPnL':>9} | "
          f"{'MaxDD$':>8} | {'MaxDD%':>7} | {'Verdict':>7}")
    print("-" * 104)
    for name, res in rows:
        s = res.stats
        dd_pct = s.get("max_drawdown_pct", 0.0)
        delta = s["total"] - base_total
        print(f"{name:>21} | {s['total']:>4} | {delta:>+6} | "
              f"{s['win_rate']:>4.0f}% | {_rr(s):>5.2f} | {s['profit_factor']:>5.2f} | "
              f"{s['expectancy']:>7.2f} | {s['net_pnl']:>9.2f} | "
              f"{s['max_drawdown']:>8.2f} | {dd_pct:>6.1f}% | {_verdict(dd_pct):>7}")
    print("=" * 104)

    singles = rows[1:-1]  # the 7 single-filter configs

    print("\nVolume impact — trades rejected vs baseline (most restrictive first):")
    for name, res in sorted(singles, key=lambda r: r[1].stats["total"]):
        rej = base_total - res.stats["total"]
        pct = (rej / base_total * 100.0) if base_total else 0.0
        kind = "entry" if name in _ENTRY_FILTERS else "exit/size"
        verb = "rejected" if rej >= 0 else "ADDED   "
        print(f"  {name:>20} ({kind:>9}): {abs(rej):>2} trades {verb} "
              f"({pct:>+4.0f}%) -> {res.stats['total']:>2} kept")

    print("\nEdge impact — Δ expectancy $/trade vs baseline (best first):")
    for name, res in sorted(singles, key=lambda r: r[1].stats["expectancy"],
                            reverse=True):
        s = res.stats
        d_exp = s["expectancy"] - base["expectancy"]
        d_dd = s.get("max_drawdown_pct", 0) - base.get("max_drawdown_pct", 0)
        verdict = "improves" if d_exp > 0 else ("hurts" if d_exp < 0 else "flat")
        print(f"  {name:>20}: exp ${s['expectancy']:>7.2f} (Δ{d_exp:>+7.2f}) | "
              f"DD {s.get('max_drawdown_pct', 0):>5.1f}% (Δ{d_dd:>+5.1f}) | {verdict}")
    print()


def main(argv=None) -> int:
    p = argparse.ArgumentParser(
        prog="run_tier_backtest",
        description="5-year small-account tier stress test for the GOLDm# engine.",
    )
    p.add_argument("--symbol", default=DEFAULTS.symbol,
                   help=f"Instrument (default: {DEFAULTS.symbol}).")
    p.add_argument("--years", type=int, default=5,
                   help="History window in years (default: 5).")
    p.add_argument("--tiers", default=",".join(str(int(t)) for t in DEFAULT_TIERS),
                   help="Comma-separated starting balances (default: 100,200,300,500).")
    p.add_argument("--risk", type=float, default=1.0,
                   help="Risk %% per trade (default: 1.0).")
    p.add_argument("--sl", type=float, default=1.5, help="SL = N x ATR (default 1.5).")
    p.add_argument("--tp", type=float, default=3.0, help="TP = N x ATR (default 3.0).")
    p.add_argument("--min-conf", type=int, default=65,
                   help="Minimum signal confidence to trade (default 65).")
    p.add_argument("--mode", choices=("baseline", "lean", "upgraded", "both", "all"),
                   default="upgraded",
                   help="baseline = raw signal; lean = regime spine only "
                        "(the one filter that improves the edge); upgraded = all 7 "
                        "filters; both = baseline+upgraded; all = baseline+lean+"
                        "upgraded (default: upgraded).")
    p.add_argument("--timeframe", default="H4",
                   help="Signal timeframe: M15/H1/H4/D1 (default: H4). H1 makes the "
                        "12-16 UTC kill-zone macro-meaningful (4 of 24 bars vs 1 of 6).")
    p.add_argument("--hold", type=int, default=None,
                   help="Max hold time in bars (default: engine's 80). On H1 use a "
                        "larger value, e.g. 320, to match the H4 holding horizon.")
    p.add_argument("--kz-start", type=int, default=12,
                   help="Kill-zone window start hour UTC (default 12).")
    p.add_argument("--kz-end", type=int, default=16,
                   help="Kill-zone window end hour UTC, exclusive (default 16).")
    p.add_argument("--dd-circuit", action="store_true",
                   help="Layer the unrealized-drawdown circuit breaker (halt@30%% / "
                        "flatten@33%% of peak equity) onto every run. Models the live "
                        "xtrade.risk.dd_circuit inside the backtest.")
    p.add_argument("--skip-subfloor", action="store_true",
                   help="Capital-adequacy guard: skip trades whose risk-based lot "
                        "would fall below the 0.1 broker minimum (i.e. the account "
                        "is too small to size the trade without oversizing).")
    p.add_argument("--spread", type=float, default=0.0,
                   help="Bid/ask spread in PRICE units charged per round-turn "
                        "(GOLDm# live ~0.32 $/oz). Default 0 = cost-free.")
    p.add_argument("--commission", type=float, default=0.0,
                   help="Round-turn commission in account currency per 1.0 lot. "
                        "Default 0 (GOLDm# is spread-only; set for raw/ECN accounts).")
    p.add_argument("--ablation", action="store_true",
                   help="Per-filter ablation: run baseline, each of the 7 filters "
                        "alone, and all-on at a single balance; rank each filter's "
                        "effect on volume and edge. Overrides --tiers/--mode.")
    p.add_argument("--ablation-balance", type=float, default=500.0,
                   help="Balance used for --ablation (default: 500).")
    args = p.parse_args(argv)

    tiers = [float(x) for x in args.tiers.split(",") if x.strip()]
    extra = _base_kwargs(
        timeframe=args.timeframe, hold=args.hold,
        kz_start=args.kz_start, kz_end=args.kz_end,
        dd_circuit=args.dd_circuit, skip_subfloor=args.skip_subfloor,
        spread=args.spread, commission=args.commission,
    )
    feature_tags = []
    if args.dd_circuit:
        feature_tags.append("dd-circuit")
    if args.skip_subfloor:
        feature_tags.append("sub-floor guard")
    feature_str = (" + " + " + ".join(feature_tags)) if feature_tags else ""
    cost_str = (f" | costs: spread ${args.spread:g}/oz, comm ${args.commission:g}/lot"
                if (args.spread or args.commission) else " | costs: NONE (gross)")

    print(f"Tier backtest — {args.symbol} {args.timeframe}, ~{args.years}y window")
    print(f"Config: SL {args.sl}xATR | TP {args.tp}xATR | min-conf "
          f"{args.min_conf} | risk {args.risk}%/trade | "
          f"kz {args.kz_start}-{args.kz_end} UTC{feature_str}{cost_str}")
    if args.ablation:
        print(f"Ablation: each filter alone @ ${int(args.ablation_balance)}")
    else:
        print(f"Tiers: {[int(t) for t in tiers]}   Mode: {args.mode}")

    try:
        from_date, to_date, a_start, a_end = _warm_up_history(args.symbol, args.years)
    except RuntimeError as exc:
        print(f"\n[ERROR] {exc}")
        return 2
    span_days = (a_end - a_start).days
    print(f"Broker history: {a_start.date()} .. {a_end.date()} "
          f"(~{span_days / 365.25:.1f}y available)")
    date_range = (from_date, to_date)

    if args.ablation:
        _run_ablation(args.symbol, date_range, args.ablation_balance,
                      risk=args.risk, sl=args.sl, tp=args.tp,
                      min_conf=args.min_conf, extra=extra)
        return 0

    mode_expand = {
        "both": ["baseline", "upgraded"],
        "all": ["baseline", "lean", "upgraded"],
    }
    modes = mode_expand.get(args.mode, [args.mode])
    labels = {
        "baseline": "BASELINE (raw signal, no filters)",
        "lean": "LEAN (regime spine only)",
        "upgraded": "UPGRADED (all 7 filters)",
    }
    for mode in modes:
        rows: list[tuple[float, BacktestResult]] = []
        for bal in tiers:
            print(f"  [{mode}{feature_str}] running ${int(bal)} ...", flush=True)
            try:
                res = _run_tier(
                    args.symbol, date_range, bal, mode=mode,
                    risk=args.risk, sl=args.sl, tp=args.tp,
                    min_conf=args.min_conf, extra=extra,
                )
            except RuntimeError as exc:
                print(f"    [skip ${int(bal)}] {exc}")
                continue
            rows.append((bal, res))
        if rows:
            _print_table(f"{labels.get(mode, mode)}{feature_str} — "
                         f"{args.symbol} {args.timeframe}", rows)
            _print_risk_notes(rows)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
