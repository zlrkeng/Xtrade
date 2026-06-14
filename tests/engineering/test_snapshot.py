"""Deterministic tests for SnapshotDataSource + the parity replay (Phase 3, Step 2).

No live feed: builds a snapshot from the golden OHLCV fixtures, verifies
SnapshotDataSource serves the frames through the DataSource Protocol, and that
analyze() over the replayed frames reproduces analyze() over the raw frames —
the regression-safe sibling of the live tools/parity_check.

Run:  python -m tests.engineering.test_snapshot
"""
from __future__ import annotations

import sys

from tests._helpers import TestRunner, close_enough, load_ohlcv

from xtrade.config import Settings
from xtrade.engineering.datasource import DataSource, SnapshotDataSource
from xtrade.quant.analysis import analyze


def _records(df):
    d = df.copy()
    if "time" in d.columns:
        d["time"] = d["time"].astype(str)
    return d.to_dict(orient="records")


def _fixture_snapshot():
    h4, d, w, m = load_ohlcv("h4"), load_ohlcv("d"), load_ohlcv("w"), load_ohlcv("m")
    snap = {
        "meta": {"symbol": "GOLDm#", "prob_symbol": "GOLDm#", "vrvp_bins": 24},
        "frames": {"GOLDm#": {
            "H4": _records(h4), "D1": _records(d),
            "W1": _records(w), "MN1": _records(m), "M15": _records(h4),
        }},
        "mtf_data": None, "td_mtf": None,
    }
    return snap, (h4, d, w, m)


def test_protocol(r: TestRunner) -> None:
    src = SnapshotDataSource(_fixture_snapshot()[0])
    r.case("SnapshotDataSource satisfies the DataSource Protocol",
           condition=isinstance(src, DataSource))


def test_serves_frames(r: TestRunner) -> None:
    snap, (h4, d, w, m) = _fixture_snapshot()
    src = SnapshotDataSource(snap)
    r.case("get_daily_ohlcv serves the captured D1", condition=len(src.get_daily_ohlcv("GOLDm#", 400)) == len(d))
    r.case("get_ohlcv serves the captured H4", condition=len(src.get_ohlcv("GOLDm#", "H4", 5000)) == len(h4))
    r.case("unknown symbol -> None", condition=src.get_daily_ohlcv("NOPE") is None)


def test_replay_reproduces_analyze(r: TestRunner) -> None:
    snap, (h4, d, w, m) = _fixture_snapshot()
    s = Settings()
    direct = analyze(df_h4=h4, df_d=d, df_w=w, df_m=m, settings=s)
    src = SnapshotDataSource(snap)
    replay = analyze(
        df_h4=src.get_ohlcv("GOLDm#", s.timeframe, s.bars),
        df_d=src.get_daily_ohlcv("GOLDm#", 400),
        df_w=src.get_weekly_ohlcv("GOLDm#", 60),
        df_m=src.get_monthly_ohlcv("GOLDm#", 36),
        settings=s,
    )
    for f in ("curr_price", "d_piv", "mr_ms", "probs", "mx_probs",
              "p_up", "p_down", "signal", "confidence", "entry_p", "sl_p", "tp1_p"):
        ok, msg = close_enough(getattr(replay, f), getattr(direct, f))
        r.case(f"snapshot replay reproduces {f}", condition=ok)


def main() -> int:
    r = TestRunner("snapshot")
    test_protocol(r)
    test_serves_frames(r)
    test_replay_reproduces_analyze(r)
    return r.finish()


if __name__ == "__main__":
    sys.exit(main())
