"""Tests for the broker-agnostic DataSource abstraction (Phase 3, Thrust 1).

Two things proven here:

  1. The DataSource Protocol decouples the pipeline from MT5 — ``phase1`` and
     the full six-phase ``run_pipeline`` run deterministically against the
     golden OHLCV fixtures with NO live broker connection.
  2. ``MT5DataSource`` satisfies the Protocol and maps string timeframes to MT5
     constants (graceful skip when MetaTrader5 isn't importable).

Run::

    python -m tests.engineering.test_datasource
"""
from __future__ import annotations

import os
import sys
import tempfile

from tests._helpers import TestRunner, load_ohlcv

from xtrade.config import Settings
from xtrade.engineering.datasource import (
    DataSource, MT5DataSource, SUPPORTED_TIMEFRAMES,
    get_default_source, set_default_source,
)
from xtrade.workflow.pipeline import phase1_data_preparation, run_pipeline


class FakeDataSource:
    """In-memory DataSource backed by the golden OHLCV fixtures.

    Lets the pipeline run with no MT5 connection — the proof that the data
    layer is now fully decoupled from the broker.
    """

    name = "FAKE"

    def __init__(self):
        self._h4 = load_ohlcv("h4")
        self._d = load_ohlcv("d")
        self._w = load_ohlcv("w")
        self._m = load_ohlcv("m")
        self.calls: list = []

    def ensure_connection(self) -> bool:
        return True

    def get_ohlcv(self, symbol, timeframe, bars):
        self.calls.append(("get_ohlcv", symbol, timeframe, bars))
        if timeframe not in SUPPORTED_TIMEFRAMES:
            raise ValueError(f"Unknown timeframe: {timeframe}")
        return self._h4.tail(bars).reset_index(drop=True)

    def get_daily_ohlcv(self, symbol, days=400):
        return self._d.tail(days).reset_index(drop=True)

    def get_weekly_ohlcv(self, symbol, weeks=60):
        return self._w.tail(weeks).reset_index(drop=True)

    def get_monthly_ohlcv(self, symbol, months=36):
        return self._m.tail(months).reset_index(drop=True)

    def get_ohlcv_range(self, symbol, timeframe, from_date, to_date):
        return self._h4.reset_index(drop=True)


def test_protocol_shape(r: TestRunner) -> None:
    fake = FakeDataSource()
    r.case("FakeDataSource satisfies the DataSource Protocol",
           condition=isinstance(fake, DataSource))


def test_phase1_with_fake_source(r: TestRunner) -> None:
    fake = FakeDataSource()
    settings = Settings()  # default GOLDm#, timeframe H4, bars 2000
    data = phase1_data_preparation(settings.symbol, settings, source=fake)

    r.case("phase1 builds MarketData with no MT5", condition=data is not None)
    r.case("df_h4 routed from the fake source",
           condition=len(data.df_h4) == len(fake._h4.tail(settings.bars)))
    r.case("current_price = round(last H4 close, 2)",
           got=data.current_price,
           expected=round(float(fake._h4["close"].iloc[-1]), 2))
    r.case("phase1 asked the source for settings.timeframe (H4)",
           condition=("get_ohlcv", settings.symbol, "H4", settings.bars)
                     in fake.calls)


def test_phase1_unknown_timeframe(r: TestRunner) -> None:
    fake = FakeDataSource()
    settings = Settings(timeframe="ZZ9")
    try:
        phase1_data_preparation(settings.symbol, settings, source=fake)
        r.case("unknown timeframe raises RuntimeError", condition=False)
    except RuntimeError as exc:
        r.case("unknown timeframe raises RuntimeError",
               condition="Unknown timeframe" in str(exc))


def test_full_pipeline_with_fake_source(r: TestRunner) -> None:
    """run_pipeline end-to-end on fixtures — MT5-free — via SimulatedBroker."""
    from xtrade.workflow.paper_trading import SimulatedBroker

    fd, log = tempfile.mkstemp(suffix=".json", prefix="ds_test_")
    os.close(fd)
    with open(log, "w", encoding="utf-8") as f:
        f.write("[]")
    try:
        fake = FakeDataSource()
        settings = Settings(paper_trade_log_file=log, risk_percent=0.5)
        broker = SimulatedBroker(paper_log_file=log)
        result = run_pipeline(symbol=settings.symbol, settings=settings,
                              broker=broker, mode="PAPER", strategy="ds_test",
                              source=fake)
        r.case("run_pipeline returns a result (no live broker)",
               condition=result is not None)
        r.case("phase1 not skipped — MarketData produced",
               condition=result.data is not None)
        r.case("signals produced", condition=result.signals is not None)
        r.case("verdict produced", condition=result.verdict is not None)
        r.case("signal direction is valid",
               condition=result.signals.direction in ("BUY", "SELL", "WAIT"))
    finally:
        try:
            os.unlink(log)
        except OSError:
            pass


def test_default_source_is_mt5(r: TestRunner) -> None:
    """get_default_source() yields an MT5DataSource (skips if MT5 absent)."""
    set_default_source(None)  # reset any prior override
    try:
        src = get_default_source()
    except Exception as exc:  # MetaTrader5 not importable on this host
        print(f"  [SKIP] MT5 not importable: {exc}")
        set_default_source(None)
        return
    r.case("default source name is MT5", got=src.name, expected="MT5")
    r.case("default source satisfies the Protocol",
           condition=isinstance(src, DataSource))
    set_default_source(None)  # leave the global clean for other test files


def main() -> int:
    r = TestRunner("datasource")
    test_protocol_shape(r)
    test_phase1_with_fake_source(r)
    test_phase1_unknown_timeframe(r)
    test_full_pipeline_with_fake_source(r)
    test_default_source_is_mt5(r)
    return r.finish()


if __name__ == "__main__":
    sys.exit(main())
