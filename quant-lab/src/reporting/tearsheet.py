"""tearsheet — Step 7 evaluation via QuantStats (institutional-grade).

Philosophy (fund-manager lens): a tearsheet answers "is this *risk-adjusted*
alpha, or leveraged beta?" — not "how much did it make?". So:

  * Risk-adjusted return is reported THREE ways — Sharpe (baseline), **Sortino**
    (downside-only), **Calmar** (CAGR ÷ MaxDD). Never total-return alone.
  * Drawdown is first-class: magnitude + recovery + the underwater plot.
  * Tail risk: **CVaR / Expected Shortfall**, skew, kurtosis — not just VaR.
  * Benchmark-relative is MANDATORY: Alpha/Beta, Information Ratio, capture,
    correlation — the report ALWAYS carries a benchmark (default: buy-&-hold the
    same symbol). The question is whether our *timing* beat just holding it.
  * Trade quality via profit factor / payoff — not retail win-rate vanity.
  * Exposure / time-in-market — Sharpe must be read against capital at risk.

The full HTML (``qs.reports.html``) renders cumulative-vs-benchmark, the
underwater/drawdown plot, the monthly-returns heatmap, rolling Sharpe, and the
return distribution. :func:`key_metrics` is the curated console summary.
"""
from __future__ import annotations

import os
from typing import Optional

import matplotlib
matplotlib.use("Agg")  # headless: must precede quantstats' pyplot import
import pandas as pd
import quantstats as qs


def portfolio_returns(pf) -> pd.Series:
    """Daily strategy returns from a vbt Portfolio (DatetimeIndex)."""
    try:
        r = pf.returns()
    except Exception:
        r = pf.value().pct_change()
    r = pd.Series(r).astype(float).fillna(0.0)
    r.index = pd.DatetimeIndex(r.index)
    return r


def buy_hold_returns(df: pd.DataFrame) -> pd.Series:
    """The honest benchmark: buy-&-hold the same instrument."""
    idx = pd.DatetimeIndex(df["time"])
    close = pd.Series(df["close"].to_numpy(dtype=float), index=idx)
    return close.pct_change().fillna(0.0).rename("Buy & Hold")


def _safe(fn, mult: float = 1.0):
    try:
        return float(fn()) * mult
    except Exception:
        return float("nan")


def key_metrics(pf, benchmark_returns: Optional[pd.Series] = None,
                rf: float = 0.0, periods: int = 252) -> dict:
    """Curated institutional metrics, grouped. Percent metrics returned ×100."""
    r = portfolio_returns(pf)
    out: dict[str, dict] = {
        "Risk-Adjusted": {
            "CAGR %": _safe(lambda: qs.stats.cagr(r), 100),
            "Sharpe": _safe(lambda: qs.stats.sharpe(r, rf=rf, periods=periods)),
            "Sortino": _safe(lambda: qs.stats.sortino(r, rf=rf, periods=periods)),
            "Calmar": _safe(lambda: qs.stats.calmar(r)),
            "Volatility (ann) %": _safe(lambda: qs.stats.volatility(r, periods=periods), 100),
        },
        "Drawdown": {
            "Max Drawdown %": _safe(lambda: qs.stats.max_drawdown(r), 100),
            "Recovery Factor": _safe(lambda: qs.stats.recovery_factor(r)),
            "Ulcer Index": _safe(lambda: qs.stats.ulcer_index(r)),
        },
        "Tail Risk": {
            "Daily VaR %": _safe(lambda: qs.stats.value_at_risk(r), 100),
            "CVaR / ES %": _safe(lambda: qs.stats.cvar(r), 100),
            "Skew": _safe(lambda: qs.stats.skew(r)),
            "Kurtosis": _safe(lambda: qs.stats.kurtosis(r)),
            "Tail Ratio": _safe(lambda: qs.stats.tail_ratio(r)),
        },
        "Trade Quality": {
            "Win Rate %": _safe(lambda: qs.stats.win_rate(r), 100),
            "Profit Factor": _safe(lambda: qs.stats.profit_factor(r)),
            "Payoff Ratio": _safe(lambda: qs.stats.payoff_ratio(r)),
            "Time in Market %": _safe(lambda: qs.stats.exposure(r), 100),
        },
    }
    if benchmark_returns is not None:
        bench = benchmark_returns.reindex(r.index).fillna(0.0)
        greeks = None
        try:
            greeks = qs.stats.greeks(r, bench, periods=periods)
        except Exception:
            pass
        out["Vs Benchmark (buy & hold)"] = {
            "Alpha (ann)": float(greeks["alpha"]) if greeks is not None and "alpha" in greeks else float("nan"),
            "Beta": float(greeks["beta"]) if greeks is not None and "beta" in greeks else float("nan"),
            "Information Ratio": _safe(lambda: qs.stats.information_ratio(r, bench)),
            "Correlation": _safe(lambda: r.corr(bench)),
            "Common Sense Ratio": _safe(lambda: qs.stats.common_sense_ratio(r)),
        }
    return out


def format_metrics(grouped: dict) -> str:
    """Pretty console block for the curated metrics."""
    lines = []
    for section, metrics in grouped.items():
        lines.append(f"\n  [{section}]")
        for name, val in metrics.items():
            lines.append(f"    {name:<22} {val:>10.3f}" if val == val  # not NaN
                         else f"    {name:<22} {'n/a':>10}")
    return "\n".join(lines)


def build_tearsheet(pf, df: pd.DataFrame,
                    benchmark_returns: Optional[pd.Series] = None,
                    out_dir: str = "reports", title: Optional[str] = None,
                    filename: Optional[str] = None) -> str:
    """Write the full QuantStats HTML tearsheet (always benchmark-relative)."""
    os.makedirs(out_dir, exist_ok=True)
    r = portfolio_returns(pf)
    if benchmark_returns is None:
        benchmark_returns = buy_hold_returns(df)
    benchmark_returns = benchmark_returns.reindex(r.index).fillna(0.0)
    out = os.path.join(out_dir, filename or "tearsheet.html")
    qs.reports.html(r, benchmark=benchmark_returns,
                    output=out, title=title or "Strategy Tearsheet")
    return out
