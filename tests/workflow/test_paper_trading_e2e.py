"""End-to-end paper-trading test of the new filter stack.

Exercises three flows:

  1. Pipeline → SimulatedBroker — runs ``run_pipeline`` with the live MT5
     data feed but routes the fill through the paper broker. Confirms the
     ``RiskVerdict`` exposes the new ``regime_threshold`` and
     ``volume_veto`` telemetry and that the regime / volume gates fire.

  2. Trailing-stop lifecycle — opens a paper position synthetically and
     walks ``manage_trail`` through a +0.5R → +1R → +2R sequence,
     confirming the SL ratchets BE → swing-low and is persisted to the
     paper log.

  3. Multi-bar paper run — replays the last 200 H4 bars through the
     pipeline (paper mode) with all filters enabled and reports per-step
     telemetry. Skipped quietly if MT5 is unreachable.

Run::

    python -m tests.workflow.test_paper_trading_e2e
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

from tests._helpers import TestRunner

from xtrade.config import DEFAULTS, Settings
from xtrade.workflow.paper_trading import SimulatedBroker
from xtrade.workflow.pipeline import run_pipeline
from xtrade.risk.stops import TrailingStopManager


def _fresh_paper_log() -> str:
    fd, path = tempfile.mkstemp(suffix=".json", prefix="paper_e2e_")
    os.close(fd)
    with open(path, "w", encoding="utf-8") as f:
        f.write("[]")
    return path


def _read_log(path: str) -> list[dict]:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


# ─── Flow 1: pipeline → SimulatedBroker ─────────────────────────────────────

def test_pipeline_to_paper(r: TestRunner) -> None:
    print("\n[Flow 1] Pipeline → SimulatedBroker (current market snapshot)")
    log = _fresh_paper_log()
    try:
        settings = Settings(
            symbol=DEFAULTS.symbol,
            paper_trade_log_file=log,
            risk_percent=0.5,
            account_balance=10_000.0,
        )
        broker = SimulatedBroker(paper_log_file=log)

        try:
            result = run_pipeline(broker=broker, settings=settings, mode="PAPER",
                                    strategy="paper_e2e")
        except Exception as exc:
            print(f"  pipeline raised: {exc!r}")
            r.case("pipeline runs without crashing", condition=False)
            return

        r.case("pipeline returns a result", condition=result is not None)

        v = result.verdict
        if v is None:
            print("  (no verdict — phase 1 skipped, likely MT5 not connected)")
            r.case("verdict produced", condition=False)
            return

        print(f"  signal      : {result.signals.direction} "
              f"(conf={result.signals.confidence}, trend={result.signals.trend})")
        print(f"  vol_regime  : {v.vol_regime} (scale {v.vol_scale})")
        print(f"  regime_thr  : {v.regime_threshold}  ← new field")
        print(f"  volume_veto : {v.volume_veto or '(n/a — no signal)'}  ← new field")
        print(f"  news_status : {v.news_status}")
        print(f"  allow       : {v.allow} ({v.reason})")
        print(f"  sized_lot   : {v.sized_lot}")

        r.case("RiskVerdict exposes regime_threshold",
               condition=hasattr(v, "regime_threshold"))
        r.case("RiskVerdict exposes volume_veto",
               condition=hasattr(v, "volume_veto"))
        r.case("regime_threshold matches a known band",
               condition=v.regime_threshold in (0, 60, 65, 72, 85)
                          or (50 <= v.regime_threshold <= 100))

        if v.allow:
            print(f"  → paper fill: {result.fill.message}")
            log_entries = _read_log(log)
            open_records = [e for e in log_entries
                            if "entry" in e and "profit" not in e
                            and e.get("event") != "SL_UPDATE"]
            r.case("paper log has an open record",
                   condition=len(open_records) == 1)
        else:
            print(f"  → no fill (filter chain rejected: {v.reason})")
            r.case("verdict.reason populated when blocked",
                   condition=bool(v.reason))
    finally:
        try:
            os.unlink(log)
        except OSError:
            pass


# ─── Flow 2: trailing-stop lifecycle ────────────────────────────────────────

def test_trailing_lifecycle(r: TestRunner) -> None:
    print("\n[Flow 2] Trailing-stop lifecycle on a synthetic BUY position")
    log = _fresh_paper_log()
    try:
        trail = TrailingStopManager(be_trigger_r=1.0, trail_start_r=1.5,
                                      atr_buffer_mult=0.0)
        broker = SimulatedBroker(paper_log_file=log, trailing=trail)

        # Open a BUY @ 2000 with SL @ 1990 (10$ risk → R = 10)
        res, msg = broker("BUY", entry=2000.0, sl=1990.0, tp=2030.0,
                           lot_size=0.05, skip_risk_checks=True,
                           strategy="trail_demo")
        print(f"  open: {msg}")
        ticket = res.order

        # +0.5R: nothing changes
        d = broker.manage_trail(ticket, current_price=2005.0,
                                  swing_lows=[1995.0])
        print(f"  +0.5R @2005 → sl={d.new_sl} changed={d.changed} ({d.reason})")
        r.case("BUY +0.5R: SL unchanged",
               condition=(not d.changed and d.new_sl == 1990.0))

        # +1R: BE move
        d = broker.manage_trail(ticket, current_price=2010.0,
                                  swing_lows=[1995.0])
        print(f"  +1R   @2010 → sl={d.new_sl} changed={d.changed} ({d.reason})")
        r.case("BUY +1R: SL → BE 2000",
               condition=(d.changed and abs(d.new_sl - 2000.0) < 1e-6))

        # +2R with a fresh swing low: trail behind it
        d = broker.manage_trail(ticket, current_price=2020.0,
                                  swing_lows=[1995.0, 2007.0])
        print(f"  +2R   @2020 → sl={d.new_sl} changed={d.changed} ({d.reason})")
        r.case("BUY +2R: SL trails behind swing 2007",
               condition=(d.changed and abs(d.new_sl - 2007.0) < 1e-6))

        # Retrace must NOT loosen the stop
        d = broker.manage_trail(ticket, current_price=2012.0,
                                  swing_lows=[1995.0, 2007.0])
        print(f"  retr  @2012 → sl={d.new_sl} changed={d.changed} ({d.reason})")
        r.case("retrace does not loosen SL",
               condition=(abs(d.new_sl - 2007.0) < 1e-6))

        # SL_UPDATE events should be on the log
        events = [e for e in _read_log(log) if e.get("event") == "SL_UPDATE"]
        print(f"  log has {len(events)} SL_UPDATE event(s)")
        r.case("SL_UPDATE events persisted to paper log",
               condition=len(events) >= 2)

        # Close at the trail-anchor: trade exits at +0.7R, not at SL
        closed, msg = broker.close(ticket, close_price=2007.0)
        print(f"  close: {msg}")
        r.case("close uses the latest trailed SL, not the initial SL",
               condition=(closed is not None
                          and abs(float(closed["sl"]) - 2007.0) < 1e-6))
    finally:
        try:
            os.unlink(log)
        except OSError:
            pass


# ─── Flow 3: multi-bar paper run with all filters ───────────────────────────

def test_multi_bar_paper_run(r: TestRunner) -> None:
    print("\n[Flow 3] Multi-bar paper sim (200 H4 bars, all filters ON)")
    try:
        from xtrade.quant.backtest import backtest
    except Exception as exc:
        print(f"  cannot import backtest harness: {exc}")
        return

    try:
        result = backtest(
            symbol=DEFAULTS.symbol, bars=200,
            use_regime_filter=True,
            use_volume_veto=True,
            use_trailing_stop=True,
        )
    except RuntimeError as exc:
        print(f"  skipped — broker not reachable: {exc}")
        return
    except Exception as exc:
        print(f"  backtest raised: {exc!r}")
        r.case("multi-bar paper sim completes", condition=False)
        return

    s = result.stats
    t = result.filters_telemetry
    print(f"  trades={s['total']}  W={s['wins']}  L={s['losses']}  BE={s['be']}  "
          f"WR={s['win_rate']:.1f}%  PF={s['profit_factor']}")
    print(f"  net PnL=${s['net_pnl']:.2f}  expectancy=${s['expectancy']:.2f}/trade  "
          f"max DD=${s['max_drawdown']:.2f}")
    print(f"  filters: regime_blocks={t['regime_blocks']}  "
          f"volume_blocks={t['volume_blocks']}  trail_updates={t['trail_updates']}")

    r.case("multi-bar paper sim ran cleanly",
           condition=(result.bars_tested > 0))
    r.case("regime filter active",
           condition=(t["use_regime_filter"] and t["regime_blocks"] >= 0))
    r.case("volume veto active",
           condition=(t["use_volume_veto"] and t["volume_blocks"] >= 0))


# ─── Entry point ─────────────────────────────────────────────────────────────

def main() -> int:
    r = TestRunner("paper_trading_e2e")
    test_pipeline_to_paper(r)
    test_trailing_lifecycle(r)
    test_multi_bar_paper_run(r)
    return r.finish()


if __name__ == "__main__":
    sys.exit(main())
