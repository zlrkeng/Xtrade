#!/usr/bin/env python
"""Post-Trade Analyst — read-only, advisory, regime-aware risk review.

WHAT
    Digests a trade log (live / paper / backtest-exported) into:
      1. equity-curve health (net, drawdown-from-peak vs the 35% KPI, streaks),
      2. canonical trade stats (reused from risk.metrics.calc_full_trade_stats),
      3. a regime overlay (current volatility regime; per-regime PF when the log
         carries a `regime` tag), and
      4. a RECOMMENDED risk_percent adjustment with plain-language reasons.

GOVERNANCE (non-negotiable — the cardinal rule of this system)
    * READ-ONLY: reads the trade log (+ optional live market data for the current
      regime) and writes ONLY its own report artifact under tools/reports/. It
      NEVER writes config, never imports/mutates the live decision path
      (analysis.analyze / pipeline / risk execution).
    * ADVISORY ONLY: it *recommends* a risk_percent multiplier (1.0 / 0.5 / 0.0).
      Applying it is a separate, human-approved, gated config change — the same
      HITL flow used for every live flag. This tool never auto-adjusts risk.

DESIGN
    The soft "yellow-light" thresholds below front-run the engine's HARD kill
    switches (DD circuit, consec-loss cap, daily-loss budget) so the operator
    gets an early warning *before* an automated halt fires. Tune them here.

DETERMINISM
    Given a fixed trade-log snapshot (and a fixed `current_regime`), the analysis
    is fully deterministic. The only live input is the current regime, which the
    CLI fetches best-effort from market data; pass --regime to pin it (and for
    reproducible runs / tests). The report's analysis block is what the tests
    assert; the filename timestamp + `generated_at` are run-time metadata.

USAGE (run from the engine root, e.g. C:\\Xtrade)
    python tools/post_trade_analyst.py                         # live log, live regime, write report
    python tools/post_trade_analyst.py --log paper_log.json    # point at a paper/backtest log
    python tools/post_trade_analyst.py --regime EXTREME --json  # pin regime + machine-readable
    python tools/post_trade_analyst.py --no-report             # stdout only, don't persist
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

from xtrade.config import Settings, DEFAULTS
from xtrade.engineering.persistence import load_log
from xtrade.risk.metrics import calc_full_trade_stats
from xtrade.risk.sizing import count_consecutive_losses

# ── SOFT "yellow-light" thresholds — advisory triggers that FRONT-RUN the hard
#    kill switches. All tunable here. Each cites the hard limit it precedes. ─────
SOFT_DD_DERISK_FRAC  = 0.165  # DD-from-peak >= this -> risk x0.5  (~half of the dd_flatten 0.33 circuit)
SOFT_DD_PAUSE_FRAC   = 0.25   # DD-from-peak >= this -> pause      (before the ~0.30 HALT / 0.33 FLATTEN circuit)
SOFT_CONSEC_LOSSES   = 3      # trailing losses >= this -> risk x0.5 (kill switch HARD-trips at max_consec_losses, =4)
SOFT_DAILY_LOSS_FRAC = 0.66   # today's realized loss >= this * max_daily_loss -> pause for the day
REGIME_PF_FLOOR      = 1.0    # current-regime realized PF < this -> risk x0.5 in that regime
REGIME_PF_MIN_TRADES = 8      # ...only when that regime bucket has >= this many closed trades
HARD_PAUSE_REGIMES   = {"EXTREME"}   # mirrors risk.regime._HARD_PAUSE_REGIMES

MULT_FULL, MULT_HALF, MULT_PAUSE = 1.0, 0.5, 0.0
_REPORT_DIR = Path(__file__).resolve().parent / "reports"


# ── pure analysis helpers (records in -> numbers out; no IO, deterministic) ─────
def _closed(records):
    """Closed trades only: records carrying a realized ``profit``, excluding the
    PARTIAL_TP scale-out bookings (which are not standalone trade outcomes)."""
    return [t for t in records if isinstance(t, dict) and "profit" in t
            and t.get("event") != "PARTIAL_TP"]


def _equity_metrics(closed, starting_balance):
    """Walk the realized-PnL equity curve from ``starting_balance``; report the
    current and max drawdown as FRACTIONS of peak equity (comparable to the
    kpi_max_dd_fraction / dd_flatten_pct circuit thresholds)."""
    eq = peak = float(starting_balance)
    max_dd = 0.0
    for t in closed:
        eq += float(t.get("profit", 0) or 0)
        if eq > peak:
            peak = eq
        if peak > 0:
            max_dd = max(max_dd, (peak - eq) / peak)
    cur_dd = (peak - eq) / peak if peak > 0 else 0.0
    return {"start": round(float(starting_balance), 2), "current": round(eq, 2),
            "peak": round(peak, 2), "net_pnl": round(eq - starting_balance, 2),
            "current_dd_frac": round(cur_dd, 4), "max_dd_frac": round(max_dd, 4)}


def _today_pnl(closed):
    """Sum of realized PnL booked today (matches the local-time ``ts_close`` the
    execution layer writes). Used against the daily-loss budget."""
    today = datetime.now().date().isoformat()
    s = 0.0
    for t in closed:
        ts = t.get("ts_close") or t.get("ts") or ""
        if isinstance(ts, str) and ts[:10] == today:
            s += float(t.get("profit", 0) or 0)
    return round(s, 2)


def _pf(trades):
    """Profit factor of a trade subset (gross win / gross loss)."""
    gw = sum(t["profit"] for t in trades if t.get("profit", 0) > 0)
    gl = sum(-t["profit"] for t in trades if t.get("profit", 0) < 0)
    if gl <= 0:
        return 99.0 if gw > 0 else 0.0
    return round(gw / gl, 2)


def _regime_buckets(closed):
    """Per-regime {n, pf, net} — only for trades that carry a ``regime`` tag.
    Today's logs don't record regime, so this is usually empty; the enabling
    enhancement is to stamp the regime onto each trade at execution time (a
    one-line addition to the close record) OR an as-of-timestamp recompute."""
    buckets = {}
    for t in closed:
        r = t.get("regime")
        if not r:
            continue
        buckets.setdefault(r, []).append(t)
    return {r: {"n": len(ts), "pf": _pf(ts),
                "net": round(sum(x.get("profit", 0) for x in ts), 2)}
            for r, ts in buckets.items()}


def _recommend(*, eq, streak, today_pnl, settings, current_regime, regime_pf):
    """Rule-based ADVISORY risk_percent multiplier. Each rule front-runs a hard
    kill switch; the strictest fired rule wins. Returns the multiplier + reasons.
    NOTE: a recommendation, not an action — the operator applies it via HITL."""
    mult = MULT_FULL
    reasons = []

    def lower_to(m, why):
        nonlocal mult
        mult = min(mult, m)
        reasons.append(why)

    cdd = eq["current_dd_frac"]
    if cdd >= SOFT_DD_PAUSE_FRAC:
        lower_to(MULT_PAUSE, f"drawdown {cdd:.1%} from peak ≥ soft-pause {SOFT_DD_PAUSE_FRAC:.0%} "
                             f"(hard FLATTEN circuit at {settings.dd_flatten_pct:.0%})")
    elif cdd >= SOFT_DD_DERISK_FRAC:
        lower_to(MULT_HALF, f"drawdown {cdd:.1%} from peak ≥ soft-derisk {SOFT_DD_DERISK_FRAC:.1%}")

    if streak >= settings.max_consec_losses:
        lower_to(MULT_PAUSE, f"{streak} consecutive losses ≥ hard cap {settings.max_consec_losses} "
                             f"(kill-switch territory)")
    elif streak >= SOFT_CONSEC_LOSSES:
        lower_to(MULT_HALF, f"{streak} consecutive losses (buffer before the {settings.max_consec_losses}-loss cap)")

    mdl = settings.max_daily_loss or (3 * settings.risk_percent * settings.account_balance / 100)
    if mdl and today_pnl <= -SOFT_DAILY_LOSS_FRAC * abs(mdl):
        lower_to(MULT_PAUSE, f"today's realized PnL ${today_pnl:.2f} past {SOFT_DAILY_LOSS_FRAC:.0%} "
                             f"of the ${abs(mdl):.0f} daily-loss budget")

    if current_regime in HARD_PAUSE_REGIMES:
        lower_to(MULT_HALF, f"current regime {current_regime} — entries already gated to conf≥85; de-risk advised")
    if (regime_pf is not None and regime_pf["n"] >= REGIME_PF_MIN_TRADES
            and regime_pf["pf"] < REGIME_PF_FLOOR):
        lower_to(MULT_HALF, f"current-regime ({current_regime}) realized PF {regime_pf['pf']} "
                            f"< {REGIME_PF_FLOOR} over {regime_pf['n']} trades")

    if not reasons:
        reasons.append("edge intact — drawdown, streak, daily-loss and regime all within tolerance")

    return {"risk_multiplier": mult,
            "current_risk_percent": settings.risk_percent,
            "recommended_risk_percent": round(settings.risk_percent * mult, 4),
            "severity": "PAUSE" if mult == 0 else ("DE-RISK" if mult < 1 else "OK"),
            "reasons": reasons}


def analyze_trade_log(records, *, settings=None, current_regime=None):
    """Pure advisory analysis: trade-log records -> report dict. Deterministic
    given ``records`` + ``current_regime``. No IO, no market fetch, no mutation."""
    s = settings or DEFAULTS
    closed = _closed(records)
    eq = _equity_metrics(closed, s.account_balance)
    streak = count_consecutive_losses(closed)
    today_pnl = _today_pnl(closed)
    buckets = _regime_buckets(closed)
    regime_pf = buckets.get(current_regime) if current_regime else None
    rec = _recommend(eq=eq, streak=streak, today_pnl=today_pnl, settings=s,
                     current_regime=current_regime, regime_pf=regime_pf)
    return {
        "closed_trades": len(closed),
        "current_regime": current_regime,
        "equity": eq,
        "consecutive_losses": streak,
        "today_pnl": today_pnl,
        "regime_buckets": buckets,
        "recommendation": rec,
    }


# ── live regime (best-effort; the only non-deterministic input) ─────────────────
def _live_regime(symbol, settings):
    """Classify the CURRENT volatility regime from live daily data. Best-effort:
    any failure (no MT5, no data) -> None, and the recommendation simply omits
    the regime overlay. Read-only."""
    try:
        from xtrade.workflow.pipeline import phase1_data_preparation
        from xtrade.quant.indicators import calc_adr
        from xtrade.risk.regime import detect_volatility_regime
        data = phase1_data_preparation(symbol, settings)
        adr, adr_pctile = calc_adr(data.df_d, settings.adr_base)
        regime, _scale = detect_volatility_regime(adr, adr_pctile)
        return regime
    except Exception:
        return None


def _render(report, log_path):
    L = []
    eq, rec = report["equity"], report["recommendation"]
    L.append(f"=== Post-Trade Analyst — {log_path} ===")
    L.append(f"closed trades: {report['closed_trades']}  |  current regime: {report['current_regime'] or 'n/a'}")
    L.append(f"equity: start ${eq['start']:.0f} -> ${eq['current']:.2f}  (net ${eq['net_pnl']:+.2f})")
    L.append(f"drawdown from peak: {eq['current_dd_frac']:.1%} now / {eq['max_dd_frac']:.1%} max  "
             f"(KPI cap 35%)")
    L.append(f"consecutive losses: {report['consecutive_losses']}   today PnL: ${report['today_pnl']:+.2f}")
    if report["regime_buckets"]:
        L.append("per-regime PF: " + ", ".join(f"{r}: PF {b['pf']} (n={b['n']})"
                                                for r, b in sorted(report["regime_buckets"].items())))
    else:
        L.append("per-regime PF: n/a (trades carry no regime tag — see _regime_buckets docstring)")
    L.append("")
    L.append(f"┃ RECOMMENDATION [{rec['severity']}]: risk_percent {rec['current_risk_percent']} "
             f"-> {rec['recommended_risk_percent']}  (×{rec['risk_multiplier']})")
    for why in rec["reasons"]:
        L.append(f"┃   • {why}")
    L.append("┃ ADVISORY ONLY — apply via a human-approved, gated config change. This tool changes nothing.")
    return "\n".join(L)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Read-only advisory post-trade risk review.")
    ap.add_argument("--log", default=None, help="trade log path (default: DEFAULTS.trade_log_file)")
    ap.add_argument("--symbol", default=None, help="symbol for the live-regime read (default: settings.symbol)")
    ap.add_argument("--regime", default=None, choices=["LOW", "NORMAL", "HIGH", "EXTREME"],
                    help="pin the current regime (skips the live fetch; use for reproducible runs/tests)")
    ap.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    ap.add_argument("--no-report", action="store_true", help="stdout only; do not persist a report artifact")
    args = ap.parse_args(argv)

    s = Settings()
    log_path = args.log or DEFAULTS.trade_log_file
    symbol = args.symbol or s.symbol

    try:
        records = load_log(log_path) or []
    except Exception as e:
        print(f"could not read trade log '{log_path}': {type(e).__name__}: {e}")
        return 1

    # Canonical stats (REUSED, not reimplemented) for the headline display.
    try:
        stats = calc_full_trade_stats(log_path)
    except Exception:
        stats = None

    current_regime = args.regime or _live_regime(symbol, s)
    report = analyze_trade_log(records, settings=s, current_regime=current_regime)
    if stats is not None:
        report["stats"] = {k: stats[k] for k in
                           ("total", "win_rate", "profit_factor", "expectancy", "net_pnl",
                            "max_drawdown", "max_consecutive_losses", "sharpe") if k in stats}

    print(_render(report, log_path))
    if args.json:
        print("\n" + json.dumps(report, indent=2, default=str))

    if not args.no_report:
        try:
            _REPORT_DIR.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            out = _REPORT_DIR / f"analyst_{stamp}.json"
            out.write_text(json.dumps({"generated_at": datetime.now().isoformat(),
                                       "log": str(log_path), **report}, indent=2, default=str) + "\n",
                           encoding="utf-8")
            print(f"\n[report written] {out}")
        except Exception as e:
            print(f"\n[report not written: {type(e).__name__}: {e}]")
    return 0


if __name__ == "__main__":
    sys.exit(main())
