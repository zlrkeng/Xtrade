"""Capture a live market snapshot for reproducible parity checks (Phase 3, Step 2).

Fetches the exact frames the unified engine consumes — through the SAME live
MT5 DataSource the dashboards use — plus the broker-coupled multi-timeframe
enrichments, runs analyze() once, and writes everything (inputs + the canonical
price/probability output) to a timestamped JSON snapshot.

A snapshot freezes one live instant so the backend can later reproduce the
dashboard's exact numbers on demand (tools/parity_check), while the regression
suite never touches the live feed.

Run:
    python -m tools.capture_snapshot                 # default symbol (config DEFAULTS)
    python -m tools.capture_snapshot XAUUSD          # explicit symbol
    python -m tools.capture_snapshot --out snap.json
"""
from __future__ import annotations

import dataclasses
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

from xtrade.config import DEFAULTS, Settings
from xtrade.engineering.datasource import get_default_source
from xtrade.quant.analysis import analyze

# Force UTF-8 stdout so output prints on legacy consoles (e.g. Windows cp874).
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass

SNAP_DIR = Path(__file__).resolve().parent.parent / "snapshots"

# Price/probability fields that define "price parity" — all derived purely from
# the captured frames (NOT wall-clock), so a replay reproduces them exactly.
_REFERENCE_FIELDS = (
    "curr_price", "d_piv", "mr_ms", "dev_piv", "adr", "adr_pctile", "atr_floor",
    "long_stop", "short_stop", "signal", "confidence", "bull_sc", "bear_sc",
    "hint", "p_up", "p_down", "bias", "probs", "mx_probs",
    "entry_p", "sl_p", "tp1_p", "tp2_p", "tp3_p", "lot",
)


def _records(df):
    if df is None:
        return None
    d = df.copy()
    if "time" in d.columns:
        d["time"] = d["time"].astype(str)   # ISO; SnapshotDataSource re-parses
    return d.to_dict(orient="records")


def _json_default(o):
    import numpy as np
    if isinstance(o, np.bool_):
        return bool(o)
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.floating):
        return float(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    raise TypeError(f"not JSON-serializable: {type(o).__name__}")


def capture(symbol: str | None = None, settings: Settings | None = None,
            vrvp_bins: int = 24) -> dict:
    s = settings or DEFAULTS
    symbol = symbol or s.symbol
    prob = getattr(s, "prob_symbol", symbol)

    src = get_default_source()
    if not src.ensure_connection():
        raise RuntimeError("MT5 not reachable — cannot capture a live snapshot.")

    df_h4 = src.get_ohlcv(symbol, s.timeframe, s.bars)
    df_d = src.get_daily_ohlcv(symbol, 400)
    df_w = src.get_weekly_ohlcv(symbol, 60)
    df_m = src.get_monthly_ohlcv(symbol, 36)
    df_m15 = src.get_ohlcv(symbol, "M15", 100)
    if any(x is None for x in (df_h4, df_d, df_w, df_m)):
        raise RuntimeError(f"Incomplete data for {symbol} — snapshot aborted.")
    df_d_prob = df_d if prob == symbol else (src.get_daily_ohlcv(prob, 400) or df_d)

    # Broker-coupled enrichments (live) — captured so the replay is deterministic.
    from xtrade.quant.smc import mtf_trend
    from xtrade.quant.signals import td_multi_tf
    mtf = mtf_trend(symbol)
    td = td_multi_tf(symbol)

    a = analyze(df_h4=df_h4, df_d=df_d, df_w=df_w, df_m=df_m, settings=s,
                df_d_prob=df_d_prob, df_m15=df_m15, mtf_data=mtf, td_mtf=td,
                vrvp_bins=vrvp_bins)

    frames = {symbol: {
        "H4": _records(df_h4), "D1": _records(df_d),
        "W1": _records(df_w), "MN1": _records(df_m), "M15": _records(df_m15),
    }}
    if prob != symbol:
        frames[prob] = {"D1": _records(df_d_prob)}

    return {
        "meta": {
            "captured_utc": datetime.now(UTC).isoformat(),
            "symbol": symbol, "prob_symbol": prob,
            "source": src.name, "vrvp_bins": vrvp_bins,
            "settings": dataclasses.asdict(s),
        },
        "frames": frames,
        "mtf_data": mtf, "td_mtf": td,
        "reference": {f: getattr(a, f) for f in _REFERENCE_FIELDS},
    }


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    out = None
    if "--out" in argv:
        i = argv.index("--out"); out = argv[i + 1]; del argv[i:i + 2]
    symbol = argv[0] if argv else None

    snap = capture(symbol)
    SNAP_DIR.mkdir(exist_ok=True)
    if out is None:
        ts = snap["meta"]["captured_utc"].replace(":", "").replace("-", "")[:13]
        safe = "".join(c if c.isalnum() else "_" for c in snap["meta"]["symbol"])
        out = SNAP_DIR / f"{safe}_{ts}.json"
    out = Path(out)
    out.write_text(json.dumps(snap, default=_json_default, indent=2), encoding="utf-8")

    r = snap["reference"]
    print(f"captured {snap['meta']['symbol']} @ {snap['meta']['captured_utc']}")
    print(f"  pivot P={r['d_piv'].get('P')}  signal={r['signal']}  conf={r['confidence']}"
          f"  up/dn={r['p_up']}/{r['p_down']}")
    print(f"  -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
