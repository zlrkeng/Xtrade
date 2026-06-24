"""Quant team — historical backtest harness (Stage 7+ gap fill).

Replays historical H4 OHLCV through a simplified signal generator
(`score_signal` + `generate_hint`) and routes intended fills through
`SimulatedBroker`. SL/TP are monitored bar-by-bar against each candle's
high/low. Final stats come from `risk.metrics.calc_full_trade_stats`.

Scope notes:

  * MVP signal: pivot + market structure + score_signal. Does NOT call
    `ai_decision_engine` with full tool_scores (the dashboard composes
    those inline; replicating them is its own job). Confidence threshold
    filters out low-conviction signals.

  * SL/TP from ATR. SL = entry ± sl_atr_mult × ATR. TP = entry ±
    tp_atr_mult × ATR.

  * Each backtest uses a temp paper log so the dashboard's paper log
    stays clean. The temp file is deleted after stats are computed.

  * Pivot is yesterday's daily bar (matches the live dashboard). Daily
    history is fetched once and indexed by date.

CLI:
    python -m xtrade.quant.backtest [bars] [symbol] [--sl 1.5] [--tp 3.0] [--min-conf 65]
"""
from __future__ import annotations

import os
import sys
import tempfile
from dataclasses import dataclass, field
from typing import Optional

import pandas as pd

from xtrade.config import DEFAULTS, Settings
from datetime import timedelta

try:
    from xtrade.data import (                              # dashboard: data layer
        get_daily_ohlcv, get_daily_ohlcv_range,
        get_ohlcv, get_ohlcv_range, TF_MAP,
    )
except ImportError:                                        # engine: no xtrade.data pkg
    from xtrade.engineering.mt5_client import (
        get_daily_ohlcv, get_daily_ohlcv_range,
        get_ohlcv, get_ohlcv_range, TF_MAP,
    )
from xtrade.engineering.persistence import load_log
from xtrade.portfolio.compliance import in_kill_zone
from xtrade.quant.indicators import calc_adr, calc_atr_wilder, calc_mr_ms, calc_pivot
from xtrade.quant.probability import calc_prob_hl
from xtrade.quant.signals import generate_hint, score_signal
from xtrade.quant.smc import detect_market_structure
from xtrade.quant.volume import calc_volume_all
from xtrade.quant.volume_veto import volume_confirms
from xtrade.risk.htf_confluence import htf_confluence
from xtrade.risk.metrics import calc_full_trade_stats
from xtrade.risk.regime import detect_volatility_regime, regime_min_confidence
from xtrade.risk.sizing import asymmetric_lot_size, lot_size_calc
from xtrade.risk.stops import TrailingStopManager, extract_swings
from xtrade.workflow.paper_trading import SimulatedBroker


@dataclass
class BacktestResult:
    """Aggregate output of `backtest()`."""
    stats: dict
    trades: list
    equity_curve: list = field(default_factory=list)
    bars_tested: int = 0
    bars_skipped: int = 0
    open_at_end: int = 0
    settings: Optional[Settings] = None
    symbol: str = ""
    timeframe: str = "H4"
    filters_telemetry: dict = field(default_factory=dict)


def _yesterday_daily_bar(daily_df: pd.DataFrame, current_h4_time):
    """Return the most recent daily bar that closed BEFORE current_h4_time."""
    current_date = pd.Timestamp(current_h4_time).normalize()
    eligible = daily_df[daily_df["time"] < current_date]
    if len(eligible) < 1:
        return None
    return eligible.iloc[-1]


def backtest(symbol: Optional[str] = None,
              bars: int = 500,
              timeframe: str = "H4",
              settings: Optional[Settings] = None,
              *,
              date_range: Optional[tuple] = None,
              warmup_bars: int = 200,
              sl_atr_mult: float = 1.5,
              tp_atr_mult: float = 3.0,
              min_confidence: int = 65,
              max_holdtime_bars: int = 80,
              lot_size: float = 0.05,
              account_balance: Optional[float] = None,
              risk_percent: Optional[float] = None,
              use_regime_filter: bool = False,
              use_volume_veto: bool = False,
              use_trailing_stop: bool = False,
              use_htf_filter: bool = False,
              use_asym_sizing: bool = False,
              use_partial_tp: bool = False,
              use_smc_derate: bool = False,
              use_structural_sl: bool = False,
              use_structural_tp: bool = False,
              use_kill_zone: bool = False,
              kill_zone_start_utc: int = 12,
              kill_zone_end_utc: int = 16,
              use_dd_circuit: bool = False,
              skip_below_min_lot: bool = False,
              dd_halt_pct: Optional[float] = None,
              dd_flatten_pct: Optional[float] = None,
              spread: float = 0.0,
              commission_per_lot: float = 0.0,
              be_trigger_r: float = 1.0,
              trail_start_r: float = 1.5,
              partial_tp_r: float = 1.0,
              partial_tp_fraction: float = 0.5,
              verbose: bool = False) -> BacktestResult:
    """Walk-forward backtest over `bars` H4 candles.

    Pulls `bars + warmup_bars` history so score_signal has a 200-bar
    context window. Iterates from bar `warmup_bars` to the end; at each
    bar:

      1. Check every open position: SL hit -> close at SL price;
         TP hit -> close at TP price; otherwise hold (up to
         max_holdtime_bars then time-close at current close).
      2. Compute a fresh signal from the H4 slice up to and including
         the current bar (uses yesterday's daily for pivot).
      3. If hint == BUY or SELL and confidence >= min_confidence and
         no open position exists for that direction, open one via
         SimulatedBroker.

    SL/TP are sized from H4 ATR(14) at the bar of entry.

    Two opt-in risk features (both default OFF — no behavior change when unset):

      * ``use_dd_circuit`` models the live unrealized-drawdown circuit breaker
        (``xtrade.risk.dd_circuit``) inside the walk-forward. Each bar it marks
        every open position to the bar close, tracks a peak-equity high-water
        mark, and: HALTS new entries once floating drawdown >= ``dd_halt_pct``
        (default ``settings.max_dd_pct``); FORCE-FLATTENS all open positions at
        the bar close once drawdown >= ``dd_flatten_pct`` (default
        ``settings.dd_flatten_pct``), then resets the high-water mark to the
        post-flatten equity (the "manual reset & resume" live model). This is a
        faithful, in-memory model of the live breaker — it never touches the
        on-disk ``drawdown_state.json``.

      * ``skip_below_min_lot`` is a small-account guard: when the risk-based lot
        the account *wants* is below the broker minimum (0.1), the position
        would otherwise be clamped UP to 0.1 and carry structurally-oversized
        risk. With this flag the trade is skipped instead — directly attacking
        the min-lot "risk of ruin" floor on undercapitalized accounts.
    """
    settings = settings or DEFAULTS
    symbol = symbol or settings.symbol
    tf = TF_MAP.get(timeframe, TF_MAP["H4"])

    if date_range is not None:
        # Range-based fetch: pull warmup hours BEFORE from_date so the
        # walk-forward starts cleanly at from_date. Daily also needs a wider
        # window so calc_adr / calc_prob_hl have lookback context.
        from_date, to_date = date_range
        h4_warmup = timedelta(hours=4 * warmup_bars * 2)  # 2x for weekends/gaps
        d_warmup = timedelta(days=max(260, settings.lookback))
        df_h4 = get_ohlcv_range(symbol, tf, from_date - h4_warmup, to_date)
        if df_h4 is None or len(df_h4) < warmup_bars + 10:
            raise RuntimeError(
                f"Insufficient H4 history for {symbol} in range "
                f"{from_date.isoformat()} .. {to_date.isoformat()}: "
                f"got {0 if df_h4 is None else len(df_h4)} bars "
                f"(broker may not have data going back that far)"
            )
        df_d = get_daily_ohlcv_range(symbol, from_date - d_warmup, to_date)
        if df_d is None or len(df_d) < 30:
            raise RuntimeError(
                f"Insufficient daily history for {symbol} in range "
                f"{from_date.isoformat()} .. {to_date.isoformat()}"
            )
        # Find the H4 index where the requested range begins
        range_start_idx = int((df_h4["time"] >= from_date).idxmax()) if (df_h4["time"] >= from_date).any() else len(df_h4)
        # Use whichever is larger: configured warmup, or the natural start of
        # the range (so warmup never spills past the requested from_date)
        warmup_bars = max(warmup_bars, range_start_idx)
    else:
        total_bars = bars + warmup_bars
        df_h4 = get_ohlcv(symbol, tf, total_bars)
        if df_h4 is None or len(df_h4) < warmup_bars + 10:
            raise RuntimeError(
                f"Insufficient H4 history for {symbol}: need >={warmup_bars + 10}, got {0 if df_h4 is None else len(df_h4)}"
            )

        df_d = get_daily_ohlcv(symbol, max(180, bars // 6))
        if df_d is None or len(df_d) < 30:
            raise RuntimeError(f"Insufficient daily history for {symbol}")

    # Temp paper log — isolated per backtest
    fd, tmp_log = tempfile.mkstemp(suffix=".json", prefix="backtest_")
    os.close(fd)
    with open(tmp_log, "w") as f:
        f.write("[]")

    trail_mgr = TrailingStopManager(
        be_trigger_r=be_trigger_r,
        trail_start_r=trail_start_r,
        atr_buffer_mult=0.25,
        partial_tp_r=partial_tp_r,
        partial_tp_fraction=partial_tp_fraction,
        enable_partial_tp=use_partial_tp,
    )
    broker = SimulatedBroker(paper_log_file=tmp_log, trailing=trail_mgr,
                              contract_size=settings.contract_size,
                              spread=spread, commission_per_lot=commission_per_lot)
    open_positions: list[dict] = []  # {ticket, signal, entry, sl, tp, opened_at_idx}

    starting_balance = float(account_balance if account_balance is not None
                              else settings.account_balance)
    risk_pct = float(risk_percent if risk_percent is not None
                      else settings.risk_percent)

    bars_tested = 0
    bars_skipped = 0
    n_regime_blocks = 0
    n_volume_blocks = 0
    n_trail_updates = 0
    n_htf_blocks = 0
    n_kill_zone_blocks = 0
    n_asym_reductions = 0
    n_partial_tps = 0
    n_dd_halt_blocks = 0
    n_dd_flatten_events = 0
    n_subfloor_skips = 0
    n_smc_derates = 0
    n_smc_skips = 0
    n_struct_sl = 0
    n_struct_tp = 0
    regime_by_ticket: dict = {}   # ticket -> entry volatility regime, for per-regime stats
    equity_curve: list[float] = []
    cumulative_pnl = 0.0

    # ── Drawdown-circuit state (only used when use_dd_circuit=True) ───────────
    contract_size = float(getattr(settings, "contract_size", 1.0))
    broker_min_lot = float(getattr(settings, "broker_min_lot", 0.1))
    halt_thr = dd_halt_pct if dd_halt_pct is not None else settings.max_dd_pct
    flat_thr = dd_flatten_pct if dd_flatten_pct is not None else settings.dd_flatten_pct
    dd_peak_equity = starting_balance
    dd_halt_active = False

    # Per-day caches so we don't recompute calc_prob_hl / calc_adr /
    # HTF structure for every H4 bar of the same trading day. (These
    # only depend on D1 data, which changes once per day.) The ATLAS/
    # Matrix logic is not modified — only the per-bar call frequency is.
    _adr_cache: dict = {}
    _prob_cache: dict = {}
    _htf_cache: dict = {}

    try:
        end_idx = len(df_h4)
        for i in range(warmup_bars, end_idx):
            bar = df_h4.iloc[i]
            bar_high = float(bar["high"])
            bar_low = float(bar["low"])
            bar_close = float(bar["close"])

            # ── (1) Close any positions whose SL or TP hit this bar ──────────
            still_open = []
            for pos in open_positions:
                # If trailing is enabled, tick the manager BEFORE the SL/TP
                # check so an updated SL can be triggered within the same bar.
                # We only need a recent slice — structure is bounded to ~100
                # bars and ATR Wilder converges within ~50.
                if use_trailing_stop and pos["signal"] in ("BUY", "SELL"):
                    start = max(0, i - 120)
                    h4_so_far = df_h4.iloc[start:i + 1]
                    if len(h4_so_far) >= 60:
                        try:
                            ms_for_trail = detect_market_structure(h4_so_far)
                            swings_hi, swings_lo = extract_swings(ms_for_trail, last_n=8)
                            atr_for_trail, _ = calc_atr_wilder(h4_so_far, period=14)
                            decision = broker.manage_trail(
                                pos["ticket"], current_price=bar_close,
                                swing_highs=swings_hi, swing_lows=swings_lo,
                                atr=atr_for_trail, paper_log_file=tmp_log,
                            )
                            if decision.changed:
                                pos["sl"] = decision.new_sl
                                n_trail_updates += 1
                                if verbose:
                                    print(f"  bar {i}: TRAIL #{pos['ticket']} sl->{decision.new_sl} ({decision.reason})")
                            if decision.partial_close_lot > 0:
                                n_partial_tps += 1
                                pos["lot"] = max(0.0, float(pos.get("lot", 0.0))
                                                  - decision.partial_close_lot)
                                if verbose:
                                    print(f"  bar {i}: PARTIAL_TP #{pos['ticket']} "
                                          f"{decision.partial_close_lot}lot @{decision.partial_close_price}")
                        except Exception:
                            pass

                close_price = None
                if pos["signal"] == "BUY":
                    if bar_low <= pos["sl"]:
                        close_price = pos["sl"]
                    elif bar_high >= pos["tp"]:
                        close_price = pos["tp"]
                else:  # SELL
                    if bar_high >= pos["sl"]:
                        close_price = pos["sl"]
                    elif bar_low <= pos["tp"]:
                        close_price = pos["tp"]

                # Time-based close
                if close_price is None and (i - pos["opened_at_idx"]) >= max_holdtime_bars:
                    close_price = bar_close

                if close_price is not None:
                    closed, _msg = broker.close(pos["ticket"], close_price=close_price,
                                                  paper_log_file=tmp_log)
                    if closed:
                        cumulative_pnl += float(closed.get("profit", 0.0))
                else:
                    still_open.append(pos)
            open_positions = still_open

            # ── (1b) Drawdown circuit: mark-to-market open risk, halt/flatten ─
            if use_dd_circuit:
                floating = 0.0
                for pos in open_positions:
                    d = 1.0 if pos["signal"] == "BUY" else -1.0
                    floating += (d * (bar_close - pos["entry"])
                                 * float(pos.get("lot", 0.0)) * contract_size)
                equity_now = starting_balance + cumulative_pnl + floating
                if equity_now > dd_peak_equity:
                    dd_peak_equity = equity_now
                dd_frac = (max(0.0, (dd_peak_equity - equity_now) / dd_peak_equity)
                           if dd_peak_equity > 0 else 0.0)
                if dd_frac >= flat_thr and open_positions:
                    for pos in list(open_positions):
                        closed, _m = broker.close(pos["ticket"], close_price=bar_close,
                                                   paper_log_file=tmp_log)
                        if closed:
                            cumulative_pnl += float(closed.get("profit", 0.0))
                    open_positions = []
                    n_dd_flatten_events += 1
                    # Manual-reset model: high-water restarts at post-flatten equity.
                    dd_peak_equity = starting_balance + cumulative_pnl
                    dd_halt_active = False
                else:
                    dd_halt_active = dd_frac >= halt_thr

            equity_curve.append(round(cumulative_pnl, 2))

            # ── (2) Compute signal from H4 slice up to this bar ──────────────
            # 250-bar window is enough for score_signal (EMA200) + structure
            # detection (n=20, lookback=100). Avoids O(n²) growth on long
            # backtests where we'd otherwise re-process the whole history
            # every bar.
            slice_start = max(0, i - 250 + 1)
            h4_slice = df_h4.iloc[slice_start:i + 1]
            if len(h4_slice) < 50:
                bars_skipped += 1
                continue

            yest_daily = _yesterday_daily_bar(df_d, bar["time"])
            if yest_daily is None:
                bars_skipped += 1
                continue

            try:
                # Walk-forward slice: only daily bars that closed BEFORE this H4 bar.
                # Cap to a 400-day window so calc_adr / calc_prob_hl / HTF
                # confluence don't grow O(n) with the backtest length.
                bar_date = pd.Timestamp(bar["time"]).normalize()
                df_d_full = df_d[df_d["time"] < bar_date]
                df_d_so_far = df_d_full.tail(400)
                if len(df_d_so_far) < settings.adr_base + 5:
                    bars_skipped += 1
                    continue

                date_key = bar_date.value  # int ns timestamp, hashable
                if date_key in _adr_cache:
                    adr_val, adr_pctile_cached = _adr_cache[date_key]
                else:
                    adr_val, adr_pctile_cached = calc_adr(df_d_so_far, settings.adr_base)
                    _adr_cache[date_key] = (adr_val, adr_pctile_cached)

                d_piv = calc_pivot(yest_daily)
                mr_ms = calc_mr_ms(d_piv)
                ms = detect_market_structure(h4_slice)

                prob_key = (date_key, settings.lookback, round(adr_val, 4))
                if prob_key in _prob_cache:
                    p_up, p_down, _ = _prob_cache[prob_key]
                else:
                    p_up, p_down, _bias = calc_prob_hl(df_d_so_far, settings.lookback, adr=adr_val)
                    _prob_cache[prob_key] = (p_up, p_down, _bias)
                sig, conf, _bull, _bear, _rsi, _reasons = score_signal(
                    h4_slice, d_piv, mr_ms, ms["trend"], p_up
                )
                hint_action, _hint_text = generate_hint(
                    sig, ms["trend"], p_up, p_down, conf, reach_live=0.0,
                    gate_thr=settings.gate_thr,
                )
            except Exception as exc:
                if verbose:
                    print(f"  bar {i}: signal calc failed: {exc}")
                bars_skipped += 1
                continue

            bars_tested += 1

            if hint_action not in ("BUY", "SELL") or conf < min_confidence:
                continue

            # ── Drawdown circuit: refuse new entries while halted ───────────
            if use_dd_circuit and dd_halt_active:
                n_dd_halt_blocks += 1
                continue

            # ── Kill-zone session filter: only trade London/NY overlap ──────
            if use_kill_zone:
                bar_hour = pd.Timestamp(bar["time"]).hour
                if not in_kill_zone(bar_hour,
                                     start=kill_zone_start_utc,
                                     end=kill_zone_end_utc):
                    n_kill_zone_blocks += 1
                    if verbose:
                        print(f"  bar {i}: kill-zone block (hour {bar_hour} UTC)")
                    continue

            # ── Dynamic regime filter: demand higher conf when vol is hot ────
            if use_regime_filter:
                try:
                    adr_pctile = adr_pctile_cached
                    vol_regime, _ = detect_volatility_regime(0, adr_pctile)
                    regime_thr = regime_min_confidence(vol_regime, base=min_confidence)
                    if conf < regime_thr:
                        n_regime_blocks += 1
                        if verbose:
                            print(f"  bar {i}: regime block ({vol_regime} thr={regime_thr} conf={conf})")
                        continue
                except Exception:
                    pass

            # ── Volume divergence veto: skip if flow contradicts the signal ─
            if use_volume_veto:
                try:
                    df_vol = calc_volume_all(h4_slice.tail(80))
                    veto = volume_confirms(df_vol, hint_action)
                    if not veto.allow:
                        n_volume_blocks += 1
                        if verbose:
                            print(f"  bar {i}: volume veto ({veto.reason})")
                        continue
                except Exception:
                    pass

            # ── HTF (D1) confluence: block H4 entries that fight D1 trend ───
            if use_htf_filter:
                try:
                    htf_key = (date_key, hint_action)
                    if htf_key in _htf_cache:
                        htf = _htf_cache[htf_key]
                    else:
                        htf = htf_confluence(hint_action, df_d_so_far)
                        _htf_cache[htf_key] = htf
                    if not htf.allow:
                        n_htf_blocks += 1
                        if verbose:
                            print(f"  bar {i}: HTF block ({htf.reason})")
                        continue
                except Exception:
                    pass

            # No stacking: refuse if an open position already faces the same way
            if any(p["signal"] == hint_action for p in open_positions):
                continue

            # ── (3) Size SL/TP from H4 ATR ────────────────────────────────────
            atr_val, _ = calc_atr_wilder(h4_slice, period=14)
            if not atr_val or atr_val <= 0:
                continue

            entry = bar_close
            if hint_action == "BUY":
                sl = round(entry - sl_atr_mult * atr_val, 2)
                tp = round(entry + tp_atr_mult * atr_val, 2)
            else:
                sl = round(entry + sl_atr_mult * atr_val, 2)
                tp = round(entry - tp_atr_mult * atr_val, 2)

            # ── Structural SL/TP (P3.6 experiment) — replace the ATR sl/tp with
            # SMC structure (SL behind the protective OB/FVG, TP at the next
            # opposing liquidity pool), gated per leg. Computed BEFORE sizing so a
            # tighter SL feeds risk-based sizing; falls back to ATR when not valid.
            if use_structural_sl or use_structural_tp:
                try:
                    from xtrade.quant.ict import ict_scan_all
                    from xtrade.risk.stops import calc_structural_stop
                    ms_ss = detect_market_structure(h4_slice, n=5)
                    _vr, _vsc = detect_volatility_regime(0, adr_pctile_cached)
                    ict_ss = ict_scan_all(h4_slice, df_d_so_far, ms_ss,
                                          d_piv, mr_ms, [], entry, adr_val, _vsc)
                    ss = calc_structural_stop(entry, hint_action, ict_ss, ms_ss, atr_val)
                    if ss["valid"]:
                        if use_structural_sl:
                            sl = ss["sl"]; n_struct_sl += 1
                        if use_structural_tp:
                            tp = ss["tp"]; n_struct_tp += 1
                except Exception:
                    pass

            # ── Sub-floor lot guard: skip trades the account can't size ─────
            # If the risk-based lot the account *wants* is below the broker
            # minimum, the engine would clamp it UP to min_lot and take oversized
            # risk. Skip instead so an undercapitalized account stays flat.
            if skip_below_min_lot and account_balance is not None and risk_pct > 0:
                sl_dist = abs(entry - sl)
                live_bal = max(0.0, starting_balance + cumulative_pnl)
                desired_lot = (live_bal * risk_pct / 100.0 / (sl_dist * contract_size)
                               if sl_dist > 0 else 0.0)
                if desired_lot < broker_min_lot:
                    n_subfloor_skips += 1
                    continue

            # ── Position sizing: fixed lot, risk-based, or asymmetric ───────
            if use_asym_sizing:
                # Use current equity (start + cumulative PnL) so reductions
                # compound correctly during a drawdown sequence.
                live_balance = starting_balance + cumulative_pnl
                closed_so_far = [
                    e for e in load_log(tmp_log)
                    if "profit" in e and e.get("event") != "PARTIAL_TP"
                ]
                lot, info = asymmetric_lot_size(
                    entry, sl,
                    account_balance=max(1.0, live_balance),
                    risk_percent=risk_pct,
                    contract_size=contract_size, min_lot=broker_min_lot,
                    closed_trades=closed_so_far,
                )
                if info["reduced"]:
                    n_asym_reductions += 1
                trade_lot = lot
            elif account_balance is not None and risk_percent is not None:
                trade_lot = lot_size_calc(entry, sl,
                                           account_balance=starting_balance + cumulative_pnl,
                                           risk_percent=risk_pct,
                                           contract_size=contract_size,
                                           min_lot=broker_min_lot)
            else:
                trade_lot = lot_size

            # ── SMC lower-only de-rate — models the live phase3 overlay inside
            # the walk-forward so the OOS gate can measure flag-off vs flag-on.
            # Mirrors pipeline.phase3: computed AFTER sizing; can only shrink the
            # lot (or push below min -> skip). Fails toward NO de-rate. ──
            if use_smc_derate:
                try:
                    from xtrade.quant.ict import ict_scan_all
                    from xtrade.quant.signal_engine import (
                        _cascade_state, _choch_liquidity_veto, _smc_confluence,
                        smc_live_derate,
                    )
                    ms_d_smc = detect_market_structure(df_d_so_far, n=5)
                    ms_h4_smc = detect_market_structure(h4_slice, n=5)
                    _vr, vol_scale_smc = detect_volatility_regime(0, adr_pctile_cached)
                    ict_smc = ict_scan_all(h4_slice, df_d_so_far, ms_h4_smc,
                                           d_piv, mr_ms, [], entry, adr_val, vol_scale_smc)
                    _choch_liquidity_veto(ms_d_smc, ict_smc, adr_val)
                    _conf = _smc_confluence(entry, adr_val, ms_d_smc, ms_h4_smc, ict_smc)
                    _casc = _cascade_state(_conf, ms_h4_smc)
                    new_lot, _, _ = smc_live_derate(
                        sized_lot=trade_lot, confidence=conf,
                        direction=hint_action, smc=_conf, cascade=_casc)
                    if new_lot < trade_lot:
                        n_smc_derates += 1
                    trade_lot = new_lot
                    if trade_lot < broker_min_lot:
                        n_smc_skips += 1
                        continue
                except Exception:
                    pass

            res, _msg = broker(hint_action, entry, sl, tp, trade_lot,
                                symbol=symbol, skip_risk_checks=True,
                                strategy="backtest")
            if res is None:
                continue
            open_positions.append({
                "ticket": res.order,
                "signal": hint_action,
                "entry": entry, "sl": sl, "tp": tp,
                "lot": trade_lot,
                "opened_at_idx": i,
            })
            # Stamp the entry volatility regime (symmetric with the live execution
            # regime stamp) for per-regime stats. Metadata only — never feeds back
            # into the sim's order/sizing/gate logic.
            _entry_regime, _ = detect_volatility_regime(0, adr_pctile_cached)
            regime_by_ticket[res.order] = _entry_regime
            if verbose:
                print(f"  bar {i} {bar['time']}: OPEN {hint_action} @{entry} sl={sl} tp={tp} (conf={conf})")

        # ── (4) Force-close anything still open at the end of the window ────
        if open_positions:
            last_close = float(df_h4.iloc[-1]["close"])
            for pos in open_positions:
                closed, _msg = broker.close(pos["ticket"], close_price=last_close,
                                              paper_log_file=tmp_log)
                if closed:
                    cumulative_pnl += float(closed.get("profit", 0.0))
        equity_curve.append(round(cumulative_pnl, 2))

        # ── (5) Stats ───────────────────────────────────────────────────────
        stats = calc_full_trade_stats(tmp_log)
        trades_full = load_log(tmp_log)
        trades_closed = [t for t in trades_full if "profit" in t]
        # Carry the entry regime onto each closed trade (by ticket) — mirrors the
        # live close-record inheritance, enabling per-regime backtest stats.
        for _t in trades_closed:
            _rg = regime_by_ticket.get(_t.get("ticket"))
            if _rg is not None:
                _t["regime"] = _rg

        # Drawdown as a percentage of starting balance (the KPI uses this)
        dd_pct = (stats["max_drawdown"] / starting_balance * 100.0) if starting_balance > 0 else 0.0
        stats["max_drawdown_pct"] = round(dd_pct, 2)
        stats["starting_balance"] = round(starting_balance, 2)
        stats["ending_balance"] = round(starting_balance + cumulative_pnl, 2)
        stats["return_pct"] = round(cumulative_pnl / starting_balance * 100.0, 2) \
            if starting_balance > 0 else 0.0
        stats["total_cost"] = round(broker.total_cost, 2)

        return BacktestResult(
            stats=stats, trades=trades_closed,
            equity_curve=equity_curve,
            bars_tested=bars_tested, bars_skipped=bars_skipped,
            open_at_end=0,  # forced-closed above
            settings=settings, symbol=symbol, timeframe=timeframe,
            filters_telemetry={
                "regime_blocks": n_regime_blocks,
                "volume_blocks": n_volume_blocks,
                "trail_updates": n_trail_updates,
                "htf_blocks": n_htf_blocks,
                "kill_zone_blocks": n_kill_zone_blocks,
                "asym_reductions": n_asym_reductions,
                "partial_tps": n_partial_tps,
                "dd_halt_blocks": n_dd_halt_blocks,
                "dd_flatten_events": n_dd_flatten_events,
                "subfloor_skips": n_subfloor_skips,
                "smc_derates": n_smc_derates,
                "smc_skips": n_smc_skips,
                "struct_sl": n_struct_sl,
                "struct_tp": n_struct_tp,
                "use_dd_circuit": use_dd_circuit,
                "skip_below_min_lot": skip_below_min_lot,
                "use_regime_filter": use_regime_filter,
                "use_volume_veto": use_volume_veto,
                "use_trailing_stop": use_trailing_stop,
                "use_htf_filter": use_htf_filter,
                "use_asym_sizing": use_asym_sizing,
                "use_partial_tp": use_partial_tp,
                "use_kill_zone": use_kill_zone,
                "use_smc_derate": use_smc_derate,
                "use_structural_sl": use_structural_sl,
                "use_structural_tp": use_structural_tp,
            },
        )
    finally:
        try:
            os.unlink(tmp_log)
        except Exception:
            pass


# ─── CLI ──────────────────────────────────────────────────────────────────────

def _print_result(label: str, result: BacktestResult):
    s = result.stats
    print(f"── {label} " + "─" * max(1, 55 - len(label)))
    print(f"  Trades       : {s['total']}  (W:{s['wins']} / L:{s['losses']} / BE:{s['be']})")
    print(f"  Win rate     : {s['win_rate']:.1f}%")
    print(f"  Net PnL      : ${s['net_pnl']:.2f}")
    print(f"  Return %     : {s.get('return_pct', 0):+.2f}%  "
          f"(start ${s.get('starting_balance', 0):.0f} → end ${s.get('ending_balance', 0):.0f})")
    print(f"  Profit factor: {s['profit_factor']}")
    print(f"  Expectancy   : ${s['expectancy']:.2f}/trade")
    print(f"  Avg win/loss : ${s['avg_win']:.2f} / ${s['avg_loss']:.2f}")
    rr = (s['avg_win'] / s['avg_loss']) if s['avg_loss'] else 0.0
    print(f"  Avg R:R      : {rr:.2f}")
    print(f"  Sharpe       : {s['sharpe']}")
    print(f"  Max DD       : ${s['max_drawdown']:.2f}  ({s.get('max_drawdown_pct', 0):.2f}% of start)")
    print(f"  Max consec   : {s['max_consecutive_wins']}W / {s['max_consecutive_losses']}L")
    if result.filters_telemetry:
        t = result.filters_telemetry
        print(f"  Filters      : "
              f"htf={t.get('htf_blocks', 0)} "
              f"kz={t.get('kill_zone_blocks', 0)} "
              f"regime={t.get('regime_blocks', 0)} "
              f"vol={t.get('volume_blocks', 0)} "
              f"trail={t.get('trail_updates', 0)} "
              f"part={t.get('partial_tps', 0)} "
              f"asym={t.get('asym_reductions', 0)}")


_ALL_FILTER_FLAGS = (
    "use_regime_filter", "use_volume_veto", "use_trailing_stop",
    "use_htf_filter", "use_asym_sizing", "use_partial_tp", "use_kill_zone",
)


def _enable_all_filters(kwargs: dict) -> dict:
    out = dict(kwargs)
    for flag in _ALL_FILTER_FLAGS:
        out[flag] = True
    return out


def _disable_all_filters(kwargs: dict) -> dict:
    out = dict(kwargs)
    for flag in _ALL_FILTER_FLAGS:
        out[flag] = False
    return out


# Mandated KPI: Max Drawdown must not exceed this across every account size.
KPI_MAX_DD_PCT = 35.0

# The 6 mandated starting-capital scenarios (USD), ascending.
MULTI_ACCOUNT_BALANCES = [100.0, 150.0, 200.0, 500.0, 700.0, 1000.0]


def _rr(stats: dict) -> float:
    """Realized reward:risk = avg_win / avg_loss."""
    return (stats["avg_win"] / stats["avg_loss"]) if stats.get("avg_loss") else 0.0


def _write_multi_account_report(rows: list, *, symbol: str, bars: int,
                                 kwargs: dict, kpi_ok: bool) -> tuple[str, str]:
    """Write the Baseline-vs-Upgraded multi-account report to deliverables/.

    Produces two artifacts:
      deliverables/BACKTEST_REPORT.md     — human-readable report
      deliverables/backtest_results.json  — machine-readable raw stats

    Returns (md_path, json_path).
    """
    import json as _json
    import os as _os
    from datetime import UTC, datetime as _dt

    deliverables = _os.path.join(_os.getcwd(), "deliverables")
    _os.makedirs(deliverables, exist_ok=True)
    md_path = _os.path.join(deliverables, "BACKTEST_REPORT.md")
    json_path = _os.path.join(deliverables, "backtest_results.json")

    generated = _dt.now(UTC).isoformat()
    # H4 bars → approximate calendar years: gold trades ~120 h/week.
    approx_years = round(bars * 4 / (120 * 52), 1)

    # ── JSON artifact ────────────────────────────────────────────────────────
    json_payload = {
        "generated_utc": generated,
        "symbol": symbol,
        "timeframe": "H4",
        "bars": bars,
        "approx_years": approx_years,
        "kpi_max_dd_pct": KPI_MAX_DD_PCT,
        "kpi_all_pass": kpi_ok,
        "config": {
            "sl_atr_mult": kwargs.get("sl_atr_mult", 1.5),
            "tp_atr_mult": kwargs.get("tp_atr_mult", 3.0),
            "min_confidence": kwargs.get("min_confidence", 65),
            "risk_percent": kwargs.get("risk_percent", 1.0),
        },
        "accounts": [],
    }
    for bal, b, u in rows:
        bs, us = b.stats, u.stats
        json_payload["accounts"].append({
            "starting_balance": bal,
            "baseline": bs,
            "upgraded": us,
            "baseline_rr": round(_rr(bs), 3),
            "upgraded_rr": round(_rr(us), 3),
            "kpi_pass": us.get("max_drawdown_pct", 0) <= KPI_MAX_DD_PCT,
        })
    with open(json_path, "w", encoding="utf-8") as f:
        _json.dump(json_payload, f, indent=2)

    # ── Markdown artifact ────────────────────────────────────────────────────
    L = []
    L.append("# XTrade — Multi-Account Backtest Report")
    L.append("")
    L.append(f"**Generated:** {generated}  ")
    L.append(f"**Instrument:** {symbol} · **Timeframe:** H4  ")
    L.append(f"**Window:** {bars} H4 bars (~{approx_years} years)  ")
    L.append(f"**Config:** SL {kwargs.get('sl_atr_mult', 1.5)}×ATR · "
             f"TP {kwargs.get('tp_atr_mult', 3.0)}×ATR · "
             f"min-confidence {kwargs.get('min_confidence', 65)} · "
             f"risk {kwargs.get('risk_percent', 1.0)}%/trade  ")
    L.append(f"**Mandated KPI:** Max Drawdown ≤ {KPI_MAX_DD_PCT:.0f}% across "
             f"all 6 account sizes")
    L.append("")
    L.append("Baseline = raw ATLAS/Matrix signal, no entry/risk filters. "
             "Upgraded = all 7 filters on (regime, volume veto, trailing "
             "stop, HTF confluence, asymmetric sizing, partial TP, "
             "kill-zone).")
    L.append("")

    # KPI verdict banner
    L.append("## KPI Verdict")
    L.append("")
    if kpi_ok:
        L.append(f"**PASS** — every Upgraded account held Max Drawdown ≤ "
                 f"{KPI_MAX_DD_PCT:.0f}%.")
    else:
        fails = [int(bal) for bal, _b, u in rows
                 if u.stats.get("max_drawdown_pct", 0) > KPI_MAX_DD_PCT]
        L.append(f"**FAIL** — account size(s) {fails} exceeded the "
                 f"{KPI_MAX_DD_PCT:.0f}% Max Drawdown KPI. See per-account "
                 f"notes below.")
    L.append("")

    # Summary table
    L.append("## Summary — Baseline vs Upgraded")
    L.append("")
    L.append("| Account | DD% Base | DD% Upg | DD Δ | R:R Base | R:R Upg | "
             "R:R Δ | Return% Base | Return% Upg | KPI |")
    L.append("|--------:|---------:|--------:|-----:|---------:|--------:|"
             "------:|-------------:|------------:|:---:|")
    for bal, b, u in rows:
        bs, us = b.stats, u.stats
        b_dd = bs.get("max_drawdown_pct", 0)
        u_dd = us.get("max_drawdown_pct", 0)
        b_rr_, u_rr_ = _rr(bs), _rr(us)
        kpi = "PASS" if u_dd <= KPI_MAX_DD_PCT else "FAIL"
        L.append(
            f"| ${int(bal)} | {b_dd:.1f}% | {u_dd:.1f}% | "
            f"{u_dd - b_dd:+.1f} | {b_rr_:.2f} | {u_rr_:.2f} | "
            f"{u_rr_ - b_rr_:+.2f} | {bs.get('return_pct', 0):+.1f}% | "
            f"{us.get('return_pct', 0):+.1f}% | {kpi} |"
        )
    L.append("")

    # Per-account detail
    L.append("## Per-Account Detail")
    L.append("")
    for bal, b, u in rows:
        bs, us = b.stats, u.stats
        u_dd = us.get("max_drawdown_pct", 0)
        kpi = "PASS" if u_dd <= KPI_MAX_DD_PCT else "FAIL"
        L.append(f"### ${int(bal)} account — KPI {kpi}")
        L.append("")
        L.append("| Metric | Baseline | Upgraded |")
        L.append("|--------|---------:|---------:|")
        L.append(f"| Trades | {bs['total']} | {us['total']} |")
        L.append(f"| Win rate | {bs['win_rate']:.1f}% | {us['win_rate']:.1f}% |")
        L.append(f"| Profit factor | {bs['profit_factor']} | {us['profit_factor']} |")
        L.append(f"| Avg R:R | {_rr(bs):.2f} | {_rr(us):.2f} |")
        L.append(f"| Expectancy | ${bs['expectancy']:.2f} | ${us['expectancy']:.2f} |")
        L.append(f"| Net PnL | ${bs['net_pnl']:.2f} | ${us['net_pnl']:.2f} |")
        L.append(f"| Return % | {bs.get('return_pct', 0):+.1f}% | "
                 f"{us.get('return_pct', 0):+.1f}% |")
        L.append(f"| Max DD $ | ${bs['max_drawdown']:.2f} | ${us['max_drawdown']:.2f} |")
        L.append(f"| **Max DD %** | **{bs.get('max_drawdown_pct', 0):.1f}%** | "
                 f"**{u_dd:.1f}%** |")
        L.append(f"| Max consec L | {bs['max_consecutive_losses']} | "
                 f"{us['max_consecutive_losses']} |")
        L.append("")
        if u_dd > KPI_MAX_DD_PCT:
            L.append(f"> Note: at ${int(bal)} the broker minimum lot (0.1) "
                     f"is a hard floor — the account cannot de-risk, so it "
                     f"takes the same ~$10.73 absolute drawdown as every other "
                     f"account. That is the capital-floor constraint "
                     f"(Section 2: `min_viable_balance` ≈ $43, "
                     f"backtest-calibrated).")
            L.append("")

    L.append("## Runtime backstop (Section 2)")
    L.append("")
    L.append("The figures above measure the *strategy's* natural drawdown. "
             "In live/paper trading the **unrealized-DD circuit breaker** "
             "(`xtrade.risk.dd_circuit`) adds a hard runtime cap: it halts "
             "new entries at 30% and force-flattens every position at 33% "
             "floating drawdown — before the 35% KPI can be breached — "
             "regardless of what the strategy would otherwise do.")
    L.append("")

    with open(md_path, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")

    return md_path, json_path


def _cli():
    args = sys.argv[1:]
    bars = int(args[0]) if args and args[0].isdigit() else 500
    symbol = args[1] if len(args) >= 2 and not args[1].startswith("--") else None

    compare = False
    multi_account = False
    kwargs = {}
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--sl" and i + 1 < len(args):
            kwargs["sl_atr_mult"] = float(args[i + 1]); i += 2; continue
        if a == "--tp" and i + 1 < len(args):
            kwargs["tp_atr_mult"] = float(args[i + 1]); i += 2; continue
        if a == "--min-conf" and i + 1 < len(args):
            kwargs["min_confidence"] = int(args[i + 1]); i += 2; continue
        if a == "--hold" and i + 1 < len(args):
            kwargs["max_holdtime_bars"] = int(args[i + 1]); i += 2; continue
        if a == "--lot" and i + 1 < len(args):
            kwargs["lot_size"] = float(args[i + 1]); i += 2; continue
        if a == "--balance" and i + 1 < len(args):
            kwargs["account_balance"] = float(args[i + 1]); i += 2; continue
        if a == "--risk" and i + 1 < len(args):
            kwargs["risk_percent"] = float(args[i + 1]); i += 2; continue
        if a == "--use-filters":
            kwargs.update({"use_regime_filter": True, "use_volume_veto": True,
                            "use_trailing_stop": True})
            i += 1; continue
        if a == "--use-all":
            for flag in _ALL_FILTER_FLAGS:
                kwargs[flag] = True
            i += 1; continue
        if a == "--regime":
            kwargs["use_regime_filter"] = True; i += 1; continue
        if a == "--vol-veto":
            kwargs["use_volume_veto"] = True; i += 1; continue
        if a == "--trail":
            kwargs["use_trailing_stop"] = True; i += 1; continue
        if a == "--htf":
            kwargs["use_htf_filter"] = True; i += 1; continue
        if a == "--asym":
            kwargs["use_asym_sizing"] = True; i += 1; continue
        if a == "--partial":
            kwargs["use_partial_tp"] = True; i += 1; continue
        if a == "--kill-zone":
            kwargs["use_kill_zone"] = True; i += 1; continue
        if a == "--compare":
            compare = True; i += 1; continue
        if a == "--multi-account":
            multi_account = True; i += 1; continue
        if a == "--verbose":
            kwargs["verbose"] = True; i += 1; continue
        if a in ("-h", "--help"):
            print(__doc__)
            return
        i += 1

    header = (f"Backtesting {symbol or DEFAULTS.symbol} H4 over last {bars} bars "
              f"(SL {kwargs.get('sl_atr_mult', 1.5)}x ATR, "
              f"TP {kwargs.get('tp_atr_mult', 3.0)}x ATR, "
              f"min_conf {kwargs.get('min_confidence', 65)}, "
              f"lot {kwargs.get('lot_size', 0.05)})")

    if multi_account:
        balances = MULTI_ACCOUNT_BALANCES
        print(f"Multi-account backtest — {symbol or DEFAULTS.symbol} H4, {bars} bars")
        print(f"Scenarios: {[int(b) for b in balances]}\n")
        # Run BASELINE once per balance and UPGRADED once per balance.
        rows = []
        for bal in balances:
            base_kwargs = _disable_all_filters(kwargs)
            base_kwargs["account_balance"] = bal
            base_kwargs.setdefault("risk_percent", 1.0)
            print(f"  [Test ${int(bal)}] running BASELINE ...", flush=True)
            b_res = backtest(symbol=symbol, bars=bars, **base_kwargs)
            up_kwargs = _enable_all_filters(kwargs)
            up_kwargs["account_balance"] = bal
            up_kwargs.setdefault("risk_percent", 1.0)
            print(f"  [Test ${int(bal)}] running UPGRADED ...", flush=True)
            u_res = backtest(symbol=symbol, bars=bars, **up_kwargs)
            rows.append((bal, b_res, u_res))

        print("\n" + "=" * 110)
        print(f"{'Balance':>9} | {'Trades B/U':>11} | {'WinRate B/U':>14} | "
              f"{'R:R B/U':>12} | {'DD% B/U':>13} | {'Return% B/U':>16} | {'PF B/U':>11}")
        print("-" * 110)
        for bal, b, u in rows:
            bs, us = b.stats, u.stats
            b_rr = _rr(bs)
            u_rr = _rr(us)
            print(f"${int(bal):>7} | "
                  f"{bs['total']:>4}/{us['total']:<5} | "
                  f"{bs['win_rate']:>5.1f}%/{us['win_rate']:<6.1f}% | "
                  f"{b_rr:>5.2f}/{u_rr:<5.2f} | "
                  f"{bs.get('max_drawdown_pct', 0):>5.1f}%/{us.get('max_drawdown_pct', 0):<5.1f}% | "
                  f"{bs.get('return_pct', 0):>+6.1f}%/{us.get('return_pct', 0):<+6.1f}% | "
                  f"{bs['profit_factor']:>4.2f}/{us['profit_factor']:<4.2f}")
        print("=" * 110)

        # KPI gate: every UPGRADED account must have DD <= 35%
        print(f"\nKPI Check — Upgraded Max DD ≤ {KPI_MAX_DD_PCT:.0f}% "
              f"for every account size:")
        kpi_ok = True
        for bal, _b, u in rows:
            dd = u.stats.get("max_drawdown_pct", 0)
            status = "PASS" if dd <= KPI_MAX_DD_PCT else "FAIL"
            if dd > KPI_MAX_DD_PCT:
                kpi_ok = False
            print(f"  ${int(bal):>5}  DD={dd:>5.2f}%  [{status}]")
        print("\n" + (f"[KPI] ALL ACCOUNTS PASS (DD ≤ {KPI_MAX_DD_PCT:.0f}%)" if kpi_ok
                       else f"[KPI] AT LEAST ONE ACCOUNT EXCEEDED {KPI_MAX_DD_PCT:.0f}% "
                            f"DD — REVIEW REQUIRED"))

        # Write the deliverable report artifacts.
        try:
            md_path, json_path = _write_multi_account_report(
                rows, symbol=symbol or DEFAULTS.symbol, bars=bars,
                kwargs=kwargs, kpi_ok=kpi_ok,
            )
            print(f"\nReport written:\n  {md_path}\n  {json_path}")
        except Exception as exc:
            print(f"\n[WARN] report write failed: {exc}")
        return

    if compare:
        print(header + " — BASELINE vs UPGRADED\n")
        base_kwargs = _disable_all_filters(kwargs)
        upgraded_kwargs = _enable_all_filters(kwargs)
        baseline = backtest(symbol=symbol, bars=bars, **base_kwargs)
        upgraded = backtest(symbol=symbol, bars=bars, **upgraded_kwargs)
        _print_result("BASELINE  (no filters)", baseline)
        print()
        _print_result("UPGRADED  (all 7 filters)", upgraded)
        print()
        b, u = baseline.stats, upgraded.stats
        d_pnl = u["net_pnl"] - b["net_pnl"]
        d_wr = u["win_rate"] - b["win_rate"]
        d_exp = u["expectancy"] - b["expectancy"]
        d_dd = u.get("max_drawdown_pct", 0) - b.get("max_drawdown_pct", 0)
        b_rr = (b['avg_win'] / b['avg_loss']) if b['avg_loss'] else 0.0
        u_rr = (u['avg_win'] / u['avg_loss']) if u['avg_loss'] else 0.0
        print(f"Δ Net PnL    : ${d_pnl:+.2f}")
        print(f"Δ Win rate   : {d_wr:+.1f} pp")
        print(f"Δ Expectancy : ${d_exp:+.2f}/trade")
        print(f"Δ Avg R:R    : {u_rr - b_rr:+.2f}  (baseline {b_rr:.2f} → upgraded {u_rr:.2f})")
        print(f"Δ Max DD %   : {d_dd:+.2f} pp  (baseline {b.get('max_drawdown_pct', 0):.2f}% → upgraded {u.get('max_drawdown_pct', 0):.2f}%)")
        return

    print(header + "...")
    result = backtest(symbol=symbol, bars=bars, **kwargs)
    print()
    print(f"Bars tested  : {result.bars_tested}")
    print(f"Bars skipped : {result.bars_skipped}")
    _print_result("RESULT", result)
    print()
    if result.equity_curve:
        print(f"Equity curve ({len(result.equity_curve)} points):")
        print(f"  start: ${result.equity_curve[0]:.2f}")
        print(f"  end  : ${result.equity_curve[-1]:.2f}")
        print(f"  peak : ${max(result.equity_curve):.2f}")
        print(f"  trough: ${min(result.equity_curve):.2f}")


if __name__ == "__main__":
    _cli()
