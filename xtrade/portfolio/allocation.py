"""Portfolio team — multi-strategy allocator (Stage 7+ gap fill).

Sits between Phase 2 (alpha research) and Phase 4 (forward testing) in the
workflow pipeline. The allocator owns the registry of strategies, each with
its own decision function and capital weight, and produces a list of
`AllocatorDecision`s per tick.

Programmatic use::

    from xtrade.portfolio.allocation import Allocator, Strategy, make_dashboard_strategy

    allocator = Allocator(base_lot=0.10)
    allocator.register(Strategy("dashboard",       weight=0.6, decision_fn=make_dashboard_strategy(min_confidence=65)))
    allocator.register(Strategy("high_conviction", weight=0.4, decision_fn=make_dashboard_strategy(min_confidence=80)))

    from xtrade.workflow.pipeline import phase1_data_preparation
    data = phase1_data_preparation("GOLDm#", DEFAULTS)
    decisions = allocator.allocate(data, DEFAULTS)
    for d in decisions:
        print(d.strategy_name, d.signals.direction if d.signals else "—", d.sized_lot)

CLI demo::

    python -m xtrade.portfolio.allocation                    # 2-strategy demo against live MT5
    python -m xtrade.portfolio.allocation --base-lot 0.05    # smaller base
    python -m xtrade.portfolio.allocation --symbol XAUUSD

Integration with `xtrade.workflow.pipeline.run_pipeline` is intentionally
left as a follow-up: this MVP establishes the contract and proves the
allocator works against live data. The pipeline currently runs a single
inline strategy; once you have ≥ 2 useful strategies, wire run_pipeline
to iterate over `allocator.allocate(...)` results instead of calling
`phase2_alpha_research` directly.
"""
from __future__ import annotations

import sys
from dataclasses import dataclass, field
from typing import Callable, Optional

from xtrade.config import DEFAULTS, Settings
from xtrade.workflow.pipeline import MarketData, Signals, phase2_alpha_research


# Type alias for clarity: decision_fn takes (data, settings) and returns
# Signals or None. None == strategy abstained for this tick. A Signals with
# direction='WAIT' is treated the same as None by the allocator (no fire).
DecisionFn = Callable[[MarketData, Settings], Optional[Signals]]


@dataclass
class Strategy:
    """One registered strategy.

    `weight` is the share of capital this strategy gets when ALL strategies
    are enabled. The allocator renormalizes when some are disabled so the
    enabled set always sums to 1.0 internally; the per-strategy `weight`
    you pass is preserved on the dataclass for display.
    """
    name: str
    weight: float
    enabled: bool = True
    decision_fn: Optional[DecisionFn] = None


@dataclass
class AllocatorDecision:
    """One strategy's verdict for one tick.

    `signals` is the strategy's raw output (may be a WAIT signal). `sized_lot`
    is what the allocator says to fire (0.0 if WAIT, abstained, or strategy
    disabled).
    """
    strategy_name: str
    weight_used: float            # normalized weight (sum across enabled = 1.0)
    signals: Optional[Signals]
    sized_lot: float


class Allocator:
    """Registry + per-tick allocation engine.

    `base_lot` is the total lot size to divide across enabled strategies.
    Each enabled strategy that emits a BUY/SELL gets ``base_lot * weight_norm``
    where `weight_norm` is its share of the currently-enabled weight pool.
    """

    def __init__(self, base_lot: float = 0.10, min_lot: float = 0.01):
        self.base_lot = float(base_lot)
        self.min_lot = float(min_lot)
        self.strategies: list[Strategy] = []

    # ── registration ──────────────────────────────────────────────────────────

    def register(self, strategy: Strategy) -> "Allocator":
        """Add a strategy. Returns self so you can chain calls."""
        if not isinstance(strategy, Strategy):
            raise TypeError(f"Expected Strategy, got {type(strategy).__name__}")
        if strategy.decision_fn is None:
            raise ValueError(f"Strategy {strategy.name!r} has no decision_fn")
        if any(s.name == strategy.name for s in self.strategies):
            raise ValueError(f"Strategy {strategy.name!r} already registered")
        self.strategies.append(strategy)
        return self

    def unregister(self, name: str) -> bool:
        """Remove a strategy by name. Returns True if anything was removed."""
        before = len(self.strategies)
        self.strategies = [s for s in self.strategies if s.name != name]
        return len(self.strategies) != before

    def set_enabled(self, name: str, enabled: bool) -> bool:
        """Toggle a strategy's enabled flag. Returns True if found."""
        for s in self.strategies:
            if s.name == name:
                s.enabled = bool(enabled)
                return True
        return False

    def enabled(self) -> list[Strategy]:
        return [s for s in self.strategies if s.enabled]

    # ── allocation ────────────────────────────────────────────────────────────

    def normalized_weights(self) -> dict:
        """Return {name: normalized_weight} for currently-enabled strategies.

        Weights are rescaled so enabled-set sum = 1.0. If no strategies are
        enabled (or all weights are zero), returns {}.
        """
        enabled = self.enabled()
        if not enabled:
            return {}
        total = sum(s.weight for s in enabled if s.weight > 0)
        if total <= 0:
            return {}
        return {s.name: float(s.weight / total) for s in enabled}

    def allocate(self, data: MarketData, settings: Optional[Settings] = None) -> list[AllocatorDecision]:
        """Run every enabled strategy's decision_fn and size its lot by weight.

        Returns one AllocatorDecision per enabled strategy. Strategies that
        abstain (return None) or emit WAIT get `sized_lot=0`. Strategies with
        a non-zero weight but zero normalized share (e.g. all enabled have
        weight=0) get `sized_lot=0`.
        """
        settings = settings or DEFAULTS
        decisions: list[AllocatorDecision] = []

        weights = self.normalized_weights()
        for strat in self.enabled():
            w_norm = weights.get(strat.name, 0.0)
            try:
                signals = strat.decision_fn(data, settings)
            except Exception as exc:
                # Strategy errors should not break the allocator — log + treat as abstain
                print(f"[allocator] {strat.name!r} decision_fn raised {exc!r}; treating as abstain",
                      file=sys.stderr)
                signals = None

            fires = (signals is not None) and getattr(signals, "direction", "WAIT") in ("BUY", "SELL")
            if fires and w_norm > 0:
                sized = round(self.base_lot * w_norm, 2)
                if sized < self.min_lot:
                    sized = self.min_lot
            else:
                sized = 0.0

            decisions.append(AllocatorDecision(
                strategy_name=strat.name,
                weight_used=w_norm,
                signals=signals,
                sized_lot=sized,
            ))

        return decisions

    def summary(self) -> str:
        """One-line human summary of registered strategies."""
        if not self.strategies:
            return "(no strategies registered)"
        parts = []
        for s in self.strategies:
            tag = "" if s.enabled else " [off]"
            parts.append(f"{s.name}@{s.weight:.0%}{tag}")
        return " + ".join(parts) + f"  base_lot={self.base_lot}"


# ─── Factories for common strategy shapes ─────────────────────────────────────

def make_dashboard_strategy(min_confidence: int = 65) -> DecisionFn:
    """Wrap the pipeline's existing alpha-research function as a Strategy.

    The wrapper post-filters: if the signal's confidence is below
    `min_confidence`, downgrades the direction to WAIT (allocator then treats
    it as no-fire). This lets multiple Strategies share the same underlying
    logic with different conviction filters — e.g. "aggressive" (conf >= 65)
    vs "high-conviction" (conf >= 80) — running side by side in the allocator.
    """
    def decision_fn(data: MarketData, settings: Settings) -> Optional[Signals]:
        signals = phase2_alpha_research(data, settings)
        if signals is None:
            return None
        if signals.confidence < min_confidence:
            # Replace direction with WAIT so allocator skips. Preserve other
            # fields for downstream consumers (UI / logging).
            from dataclasses import replace
            return replace(signals, direction="WAIT")
        return signals
    decision_fn.__name__ = f"dashboard_strategy_conf{min_confidence}"
    return decision_fn


def default_allocator(base_lot: float = 0.10) -> Allocator:
    """Convenience: an Allocator pre-populated with the single dashboard strategy
    at 100% weight. Lets you start using the allocator immediately while
    additional strategies are built out.
    """
    alloc = Allocator(base_lot=base_lot)
    alloc.register(Strategy("dashboard", weight=1.0,
                              decision_fn=make_dashboard_strategy(min_confidence=65)))
    return alloc


# ─── CLI demo ─────────────────────────────────────────────────────────────────

def _cli():
    import argparse
    p = argparse.ArgumentParser(prog="python -m xtrade.portfolio.allocation",
                                  description="Multi-strategy allocator demo.")
    p.add_argument("--base-lot", type=float, default=0.10,
                    help="Total lot pool to split across enabled strategies (default 0.10)")
    p.add_argument("--symbol", default=None, help="Override DEFAULTS.symbol")
    args = p.parse_args()

    from xtrade.workflow.pipeline import phase1_data_preparation

    alloc = Allocator(base_lot=args.base_lot)
    alloc.register(Strategy("aggressive",      weight=0.60,
                              decision_fn=make_dashboard_strategy(min_confidence=55)))
    alloc.register(Strategy("balanced",        weight=0.30,
                              decision_fn=make_dashboard_strategy(min_confidence=65)))
    alloc.register(Strategy("high_conviction", weight=0.10,
                              decision_fn=make_dashboard_strategy(min_confidence=85)))

    print(f"Allocator: {alloc.summary()}")
    print(f"Normalized weights (all enabled): {alloc.normalized_weights()}")
    print("")
    print("Fetching live data ...")
    data = phase1_data_preparation(args.symbol or DEFAULTS.symbol, DEFAULTS)
    print(f"  symbol={data.symbol} current_price={data.current_price}")
    print("")

    decisions = alloc.allocate(data, DEFAULTS)
    print(f"{len(decisions)} decisions:")
    for d in decisions:
        sig = d.signals
        if sig is None:
            line = "abstain"
        else:
            line = f"{sig.direction} conf={sig.confidence} score={sig.score}"
        print(f"  {d.strategy_name:<20}  weight={d.weight_used:.2%}  sized_lot={d.sized_lot}  -> {line}")


if __name__ == "__main__":
    _cli()
