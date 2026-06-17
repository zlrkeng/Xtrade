"""Regression tests for the symbol-metadata registry (single source of truth).

Ports the dashboard's golden values into the engine so the two trees' ``symbols.py``
can be locked byte-identical by the divergence tripwire. The contract/min-lot
cases are the guardrail against the GOLDm# "10x bug" (modeling 1-oz mini-gold as
100-oz standard gold); the usd_factor cases guard the ~151x USDJPY bug.
"""
from __future__ import annotations

import sys

from tests._helpers import TestRunner
from xtrade import symbols


def main() -> int:
    r = TestRunner("symbols")

    # ── Asset classification (the bug source: gold/FX/JPY/index/crypto) ──────
    r.case("XAUUSD -> metal", got=symbols.asset_class("XAUUSD"), expected="metal")
    r.case("GOLDm# (broker rename) -> metal", got=symbols.asset_class("GOLDm#"), expected="metal")
    r.case("EURUSD -> fx", got=symbols.asset_class("EURUSD"), expected="fx")
    r.case("USDJPY -> fx_jpy", got=symbols.asset_class("USDJPY"), expected="fx_jpy")
    r.case("DXY -> index", got=symbols.asset_class("DXY"), expected="index")
    r.case("BTC -> crypto", got=symbols.asset_class("BTC"), expected="crypto")

    # ── Contract size — the 10x-bug guardrail ────────────────────────────────
    r.case("contract GOLDm# = 1.0 (broker mini-gold)", got=symbols.contract_size("GOLDm#"), expected=1.0)
    r.case("contract standard gold = 100", got=symbols.contract_size("XAUUSD"), expected=100.0)
    r.case("contract silver = 5000", got=symbols.contract_size("XAGUSD"), expected=5000.0)
    r.case("contract FX = 100k", got=symbols.contract_size("EURUSD"), expected=100000.0)
    r.case("contract crypto = 1", got=symbols.contract_size("BTC"), expected=1.0)

    # ── Minimum lot ──────────────────────────────────────────────────────────
    r.case("min_lot GOLDm# = 0.1 (broker-verified)", got=symbols.min_lot("GOLDm#"), expected=0.1)
    r.case("min_lot standard gold = 0.01", got=symbols.min_lot("XAUUSD"), expected=0.01)
    r.case("min_lot FX = 0.01", got=symbols.min_lot("EURUSD"), expected=0.01)

    # ── Price decimals (gold must be 2, not 5 — the harness-caught bug) ──────
    r.case("decimals gold = 2", got=symbols.price_decimals("XAUUSD"), expected=2)
    r.case("decimals FX = 5", got=symbols.price_decimals("EURUSD"), expected=5)
    r.case("decimals JPY = 3", got=symbols.price_decimals("USDJPY"), expected=3)

    # ── Quote currency + USD P/L conversion (the JPY fix) ───────────────────
    r.case("quote EURUSD = USD", got=symbols.quote_ccy("EURUSD"), expected="USD")
    r.case("quote USDJPY = JPY", got=symbols.quote_ccy("USDJPY"), expected="JPY")
    r.case("usd_factor USD-quote = 1.0", got=symbols.usd_pnl_factor("EURUSD", 1.16), expected=1.0)
    r.case("usd_factor GOLDm# = 1.0", got=symbols.usd_pnl_factor("GOLDm#", 4500), expected=1.0)
    r.case("usd_factor USDJPY = 1/price (the ~151x fix)", got=symbols.usd_pnl_factor("USDJPY", 150.0),
           expected=1.0 / 150.0, abs_tol=1e-6)

    return r.finish()


if __name__ == "__main__":
    sys.exit(main())
