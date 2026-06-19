"""Six-phase systematic trading workflow orchestrator.

Encodes the framework's six phases as named functions and a `run_pipeline()`
driver. Composes calls into xtrade.engineering / xtrade.quant / xtrade.risk so
the same logic can drive the Streamlit dashboard, paper trading, backtesting,
and cron-driven automation without copy-paste.

Phase mapping:
    Phase 1  Idea Generation & Data Prep        -> phase1_data_preparation
    Phase 2  Alpha Research                     -> phase2_alpha_research
    Phase 3  Risk Assessment & Stress Testing   -> phase3_risk_assessment
    Phase 4  Paper / Forward Testing            -> phase4_forward_testing
    Phase 5  Production / Capital Allocation    -> phase5_production
    Phase 6  Monitoring & Rebalancing           -> phase6_monitoring

The pipeline is library code: no Streamlit imports, no global side effects,
no MT5 connection at import time. ensure_mt5() is called lazily inside
phase1_data_preparation.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Optional

import pandas as pd

from xtrade.config import DEFAULTS, Settings
from xtrade.engineering.datasource import DataSource, get_default_source
from xtrade.quant.analysis import analyze
from xtrade.quant.indicators import (
    calc_adr, calc_atr_wilder, calc_mr_ms, calc_pivot,
)
from xtrade.quant.probability import calc_prob_hl
from xtrade.portfolio.compliance import in_kill_zone
from xtrade.quant.signals import generate_hint, score_signal
from xtrade.quant.smc import detect_market_structure
from xtrade.quant.volume import calc_volume_all
from xtrade.quant.volume_veto import volume_confirms
from xtrade.engineering.persistence import load_log
from xtrade.risk.htf_confluence import htf_confluence
from xtrade.risk.news_filter import check_news_filter
from xtrade.risk.regime import detect_volatility_regime, regime_entry_gate
from xtrade.risk.sizing import asymmetric_lot_size, lot_size_calc
from xtrade.risk.trade_manager import classify_entry
from xtrade import symbols
from xtrade.risk.stops import calc_atr_stop
from datetime import UTC, datetime


# ─── Result dataclasses ──────────────────────────────────────────────────────

@dataclass
class MarketData:
    """Phase 1 output. Multi-timeframe OHLCV bundle."""
    symbol: str
    df_h4: pd.DataFrame
    df_d: pd.DataFrame
    df_w: pd.DataFrame
    df_m: pd.DataFrame
    current_price: float


@dataclass
class Signals:
    """Phase 2 output. Alpha-research verdict + supporting context."""
    direction: str            # 'BUY' / 'SELL' / 'WAIT'
    hint: str                 # human-readable hint ('BUY bias↑ conf=75%', etc.)
    confidence: int           # 0-100
    score: int                # bull - bear, signed
    bull_pct: int
    bear_pct: int
    rsi: float
    trend: str                # 'UP' / 'DOWN' / 'CHOP' / 'NEUTRAL'
    pivot: dict
    mr_ms: dict
    market_structure: dict
    rationale: list = field(default_factory=list)
    entry: float = 0.0
    sl: float = 0.0
    tp: float = 0.0
    atr_floor: float = 0.0
    smc: Optional[dict] = None    # P2.2 SMC confluence+cascade (None unless flag on)


@dataclass
class RiskVerdict:
    """Phase 3 output. Allow/block + sized lot + risk context."""
    allow: bool
    reason: str               # 'OK' / 'NEWS_DANGER' / 'SIGNAL_WAIT' / etc.
    sized_lot: float
    news_status: str          # 'CLEAR' / 'CAUTION' / 'DANGER'
    news_message: str
    vol_regime: str           # 'LOW' / 'NORMAL' / 'HIGH' / 'EXTREME'
    vol_scale: float
    # Dynamic-regime + volume-veto telemetry (added with the three-part
    # entry-filter upgrade). ``regime_threshold`` is the min confidence
    # demanded by the regime; ``volume_veto`` is a one-line summary of
    # the divergence check.
    regime_threshold: int = 0
    volume_veto: str = ""
    # Drawdown-control upgrades (HTF confluence, kill zone, asym sizing).
    htf_check: str = ""           # one-line HTF verdict
    kill_zone_ok: bool = True
    sizing_note: str = ""         # records asymmetric sizing reductions


@dataclass
class Fill:
    """Phase 4 output. Realized fill (live or paper) or skipped intent."""
    ticket: Optional[int]
    signal: str
    entry: float
    sl: float
    tp: float
    lot: float
    timestamp: str
    mode: str                 # 'LIVE' / 'PAPER' / 'SKIPPED'
    message: str


@dataclass
class Position:
    """Phase 5 output. Allocator-routed position handle."""
    ticket: int
    signal: str
    entry: float
    lot: float
    sl: float
    tp: float


@dataclass
class PipelineResult:
    """Final aggregate result of run_pipeline()."""
    skipped: bool
    skip_reason: Optional[str]
    data: Optional[MarketData]
    signals: Optional[Signals]
    verdict: Optional[RiskVerdict]
    fill: Optional[Fill]
    position: Optional[Position]
    monitor: dict = field(default_factory=dict)


# ─── Phase 1 — Idea Generation & Data Preparation ────────────────────────────

def phase1_data_preparation(symbol: str, settings: Settings,
                            source: Optional[DataSource] = None) -> MarketData:
    """Fetch H4 / Daily / Weekly / Monthly OHLCV through a DataSource.

    ``source`` defaults to the process-wide MT5 source
    (:func:`get_default_source`), so every existing caller is unaffected. Pass
    an explicit DataSource to drive the pipeline from any venue — or from
    fixtures in tests, with no broker connection at all.

    Raises RuntimeError if the timeframe is unknown or any timeframe returns
    no data (broker disconnected, symbol unknown, etc.). Pipeline callers
    should catch this and surface it as a skip.
    """
    source = source or get_default_source()

    try:
        df_h4 = source.get_ohlcv(symbol, settings.timeframe, settings.bars)
    except ValueError as exc:
        # Unknown timeframe — preserve phase1's historical RuntimeError contract.
        raise RuntimeError(str(exc)) from exc
    df_d = source.get_daily_ohlcv(symbol, 400)
    df_w = source.get_weekly_ohlcv(symbol, 60)
    df_m = source.get_monthly_ohlcv(symbol, 36)

    missing = [name for name, df in (("H4", df_h4), ("D", df_d), ("W", df_w), ("M", df_m)) if df is None]
    if missing:
        raise RuntimeError(f"Cannot fetch data for {symbol} on timeframes: {missing}")

    current_price = round(df_h4["close"].iloc[-1], 2)
    return MarketData(symbol=symbol, df_h4=df_h4, df_d=df_d, df_w=df_w, df_m=df_m,
                      current_price=current_price)


# ─── Phase 2 — Alpha Research ────────────────────────────────────────────────

def phase2_alpha_research(data: MarketData, settings: Settings) -> Signals:
    """Derive the trade Signals from the unified analysis engine.

    Delegates to :func:`xtrade.quant.analysis.analyze` — the SAME engine the
    dashboard renders from — and maps its rich :class:`Analysis` onto the
    pipeline's ``Signals`` contract. This replaces the old leaner MVP
    composition so the pipeline and the dashboard now act on ONE identical
    edge (winter pivots, detect_trend with the configured swing order, live
    reach), not two approximations that could silently diverge.
    """
    a = analyze(
        df_h4=data.df_h4, df_d=data.df_d, df_w=data.df_w, df_m=data.df_m,
        current_price=data.current_price, settings=settings,
    )
    trend = a.ms.get("trend") if isinstance(a.ms, dict) else a.trend_dir
    return Signals(
        direction=a.signal, hint=a.hint_detail, confidence=a.confidence,
        score=a.bull_sc - a.bear_sc, bull_pct=a.bull_sc, bear_pct=a.bear_sc,
        rsi=a.rsi_v, trend=trend, pivot=a.d_piv, mr_ms=a.mr_ms,
        market_structure=a.ms, rationale=a.reasons,
        entry=round(a.entry_p, 2), sl=round(a.sl_p, 2), tp=round(a.tp1_p, 2),
        atr_floor=a.atr_floor, smc=a.smc,
    )


# ─── Phase 3 — Risk Assessment & Stress Testing ──────────────────────────────

def phase3_risk_assessment(signals: Signals, data: MarketData,
                            settings: Settings) -> RiskVerdict:
    """Apply risk gates: news blackout, volatility regime, lot sizing.

    Returns RiskVerdict with allow=False and a reason string if any gate trips.
    Stage 7 additions (kill switch, exposure cap, VaR) plug in here.

    Entry filters (do NOT touch ATLAS/Matrix zone detection — that lives in
    phase 2). Order of evaluation:
      1. Signal must be actionable.
      2. News DANGER → hard block.
      3. Regime/confidence gate (EXTREME vol pauses trading or demands ≥ 85).
      4. Volume divergence veto (CVD + delta-momentum must back the signal).
      5. Lot sizing.
    """
    news_status, news_msg, _ = check_news_filter()

    adr, adr_pctile = calc_adr(data.df_d, settings.adr_base)
    vol_regime, vol_scale = detect_volatility_regime(adr, adr_pctile)

    regime_thr = 0
    volume_veto_note = ""
    htf_note = ""
    sizing_note = ""
    kz_ok = True

    if signals.direction == "WAIT" or signals.sl <= 0:
        sized_lot = 0.0
        allow = False
        reason = "SIGNAL_WAIT"
    elif news_status == "DANGER":
        sized_lot = 0.0
        allow = False
        reason = f"NEWS_DANGER ({news_msg})"
    else:
        # Kill-zone session filter (London/NY overlap, 12-16 UTC).
        hour_utc = datetime.now(UTC).hour
        kz_ok = in_kill_zone(hour_utc)
        if not kz_ok:
            sized_lot = 0.0
            allow = False
            reason = f"KILL_ZONE: hour {hour_utc} UTC outside 12-16"
        else:
            regime_ok, regime_reason, regime_thr = regime_entry_gate(
                signals.confidence, vol_regime, news_status=news_status,
            )
            if not regime_ok:
                sized_lot = 0.0
                allow = False
                reason = regime_reason
            else:
                df_vol = calc_volume_all(
                    data.df_h4,
                    mfi_period=settings.atr_period,
                    obv_period=settings.obv_trend_period,
                    spike_mult=settings.volume_spike_mult,
                )
                veto = volume_confirms(df_vol, signals.direction)
                volume_veto_note = veto.reason
                if not veto.allow:
                    sized_lot = 0.0
                    allow = False
                    reason = f"VOLUME_VETO: {veto.reason}"
                else:
                    htf = htf_confluence(signals.direction, data.df_d, data.df_w)
                    htf_note = htf.reason
                    if not htf.allow:
                        sized_lot = 0.0
                        allow = False
                        reason = htf.reason
                    else:
                        try:
                            closed = [t for t in load_log(settings.trade_log_file)
                                       if "profit" in t and t.get("event") != "PARTIAL_TP"]
                        except Exception:
                            closed = []
                        # Pyramiding guard: 2nd/3rd adds size at half risk (the
                        # hard count cap is enforced separately by risk.exposure
                        # in execute_trade). Falls back to 0 (full risk) w/o MT5.
                        try:
                            from xtrade.engineering.execution import get_positions
                            _n_open = len(get_positions(symbol=settings.symbol))
                        except Exception:
                            _n_open = 0
                        _add = classify_entry(_n_open)
                        sized_lot, sinfo = asymmetric_lot_size(
                            signals.entry, signals.sl,
                            account_balance=settings.account_balance,
                            risk_percent=settings.risk_percent,
                            closed_trades=closed,
                            contract_size=symbols.contract_size(settings.symbol),
                            usd_factor=symbols.usd_pnl_factor(settings.symbol, signals.entry),
                            min_lot=symbols.min_lot(settings.symbol),
                            risk_factor=_add.risk_factor,
                        )
                        if sinfo["reduced"]:
                            sizing_note = (f"ASYM: {sinfo['streak']} losses, "
                                            f"scale {sinfo['scale']} ({sinfo['base_lot']} → {sized_lot})")
                        if _add.is_add:
                            sizing_note = ((sizing_note + " | " if sizing_note else "")
                                            + f"PYRAMID {_add.reason}")
                        if sized_lot < settings.broker_min_lot:
                            allow = False
                            reason = "LOT_BELOW_MIN"
                        else:
                            allow = True
                            reason = "OK"
                            # P2.2 — lower-only SMC de-rate. Runs ONLY here, after
                            # every hard gate (news / kill-zone / regime / volume /
                            # HTF) has already passed, so it can only shrink the lot
                            # (or push it below min → SKIP) — never override a cap.
                            if settings.enable_smc_confluence and signals.smc:
                                from xtrade.quant.signal_engine import smc_live_derate
                                sized_lot, _smc_conf, _smc_note = smc_live_derate(
                                    sized_lot=sized_lot,
                                    confidence=signals.confidence,
                                    direction=signals.direction,
                                    smc=signals.smc.get("confluence"),
                                    cascade=signals.smc.get("cascade"))
                                if _smc_note:
                                    sizing_note = ((sizing_note + " | " if sizing_note else "")
                                                   + _smc_note)
                                if sized_lot < settings.broker_min_lot:
                                    allow = False
                                    reason = "LOT_BELOW_MIN_SMC"

    return RiskVerdict(
        allow=allow, reason=reason, sized_lot=sized_lot,
        news_status=news_status, news_message=news_msg,
        vol_regime=vol_regime, vol_scale=vol_scale,
        regime_threshold=regime_thr, volume_veto=volume_veto_note,
        htf_check=htf_note, kill_zone_ok=kz_ok, sizing_note=sizing_note,
    )


# ─── Phase 4 — Paper / Forward Testing & Live Execution ─────────────────────

# Broker callable signature: (signal, entry, sl, tp, lot, *, symbol, trade_log_file)
# -> (res_or_None, message). The default LIVE broker is engineering.execution.execute_trade.
# Paper-trading SimulatedBroker (Stage 7) will provide the same shape.
BrokerCallable = Callable[..., tuple]


def phase4_forward_testing(signals: Signals, verdict: RiskVerdict,
                            settings: Settings, broker: BrokerCallable,
                            symbol: str, mode: str = "LIVE",
                            strategy: str = "pipeline") -> Fill:
    """Route the signal through the broker (or skip if verdict.allow is False).

    `broker` can be the live `execute_trade` (default) or a SimulatedBroker.
    `mode` is tagged onto the Fill for downstream consumers.
    `strategy` is persisted in the trade log so per-strategy stats split
    cleanly between pipeline runs, dashboard fires, daemon trips, etc.
    """
    timestamp = datetime.now().isoformat()

    if not verdict.allow:
        return Fill(
            ticket=None, signal=signals.direction,
            entry=signals.entry, sl=signals.sl, tp=signals.tp,
            lot=verdict.sized_lot, timestamp=timestamp,
            mode="SKIPPED", message=verdict.reason,
        )

    res, msg = broker(
        signals.direction, signals.entry, signals.sl, signals.tp, verdict.sized_lot,
        symbol=symbol, trade_log_file=settings.trade_log_file,
        strategy=strategy,
    )
    ticket = res.order if res is not None and hasattr(res, "order") else None

    return Fill(
        ticket=ticket, signal=signals.direction,
        entry=signals.entry, sl=signals.sl, tp=signals.tp,
        lot=verdict.sized_lot, timestamp=timestamp,
        mode=mode, message=msg,
    )


# ─── Phase 5 — Production / Capital Allocation ───────────────────────────────

def phase5_production(fill: Fill, settings: Settings) -> Optional[Position]:
    """Allocator pass-through. Stage 7's portfolio.allocation.allocate() will
    decide whether and how much capital this strategy gets at runtime. For
    now, every accepted fill becomes a tracked Position.
    """
    if fill.ticket is None:
        return None
    return Position(
        ticket=fill.ticket, signal=fill.signal,
        entry=fill.entry, lot=fill.lot,
        sl=fill.sl, tp=fill.tp,
    )


# ─── Phase 6 — Monitoring & Rebalancing ──────────────────────────────────────

def phase6_monitoring(position: Optional[Position], fill: Fill, signals: Signals,
                       data: MarketData, settings: Settings) -> dict:
    """Emit a monitoring snapshot. Trade-log persistence already happened in
    Phase 4 (engineering.execution.execute_trade writes to trade_log_file
    on successful fills). This phase returns a structured record that
    Stage 7's workflow.monitor would also push to volume_monitor_log.json.
    """
    return {
        "timestamp": datetime.now().isoformat(),
        "symbol": data.symbol,
        "current_price": data.current_price,
        "signal": signals.direction,
        "confidence": signals.confidence,
        "trend": signals.trend,
        "vol_regime_at_decision": None,  # populated by run_pipeline from verdict
        "fill_mode": fill.mode,
        "fill_message": fill.message,
        "position_ticket": position.ticket if position else None,
    }


# ─── Driver ───────────────────────────────────────────────────────────────────

def run_pipeline(symbol: Optional[str] = None,
                  settings: Optional[Settings] = None,
                  broker: Optional[BrokerCallable] = None,
                  mode: str = "LIVE",
                  strategy: str = "pipeline",
                  source: Optional[DataSource] = None) -> PipelineResult:
    """Run all six phases. Returns a PipelineResult with each phase's output.

    Default `broker` is the live MT5 executor. Pass a SimulatedBroker for
    paper-trading (Stage 7). `mode` is informational ('LIVE' / 'PAPER' /
    'BACKTEST') and is stamped onto the Fill. `strategy` tags each fill in
    the trade log for per-strategy stats (calc_per_strategy_stats).

    `source` is the market-data feed (a DataSource). It defaults to the
    process-wide MT5 source; pass an explicit one to run against another
    venue or against fixtures with no broker.
    """
    settings = settings or DEFAULTS
    symbol = symbol or settings.symbol
    if broker is None:
        # Lazy import keeps this module import-clean (no MetaTrader5 needed to
        # import the pipeline); only a LIVE run with the default broker pulls it.
        from xtrade.engineering.execution import execute_trade as _live_execute_trade
        broker = _live_execute_trade

    try:
        data = phase1_data_preparation(symbol, settings, source)
    except RuntimeError as exc:
        return PipelineResult(
            skipped=True, skip_reason=f"PHASE1_FAILED: {exc}",
            data=None, signals=None, verdict=None, fill=None, position=None,
        )

    signals = phase2_alpha_research(data, settings)
    verdict = phase3_risk_assessment(signals, data, settings)
    fill = phase4_forward_testing(signals, verdict, settings, broker, symbol,
                                   mode=mode, strategy=strategy)
    position = phase5_production(fill, settings)
    monitor = phase6_monitoring(position, fill, signals, data, settings)
    monitor["vol_regime_at_decision"] = verdict.vol_regime

    return PipelineResult(
        skipped=not verdict.allow,
        skip_reason=verdict.reason if not verdict.allow else None,
        data=data, signals=signals, verdict=verdict,
        fill=fill, position=position, monitor=monitor,
    )


if __name__ == "__main__":
    # Smoke-run against default settings. Requires MT5 to be reachable.
    result = run_pipeline()
    print(f"skipped         : {result.skipped}")
    print(f"skip_reason     : {result.skip_reason}")
    if result.signals:
        print(f"direction       : {result.signals.direction}")
        print(f"confidence      : {result.signals.confidence}")
        print(f"trend           : {result.signals.trend}")
        print(f"entry/sl/tp     : {result.signals.entry} / {result.signals.sl} / {result.signals.tp}")
    if result.verdict:
        print(f"verdict.allow   : {result.verdict.allow} ({result.verdict.reason})")
        print(f"sized_lot       : {result.verdict.sized_lot}")
        print(f"news_status     : {result.verdict.news_status}")
        print(f"vol_regime      : {result.verdict.vol_regime}")
    if result.fill:
        print(f"fill.mode       : {result.fill.mode}")
        print(f"fill.message    : {result.fill.message}")
        print(f"fill.ticket     : {result.fill.ticket}")
