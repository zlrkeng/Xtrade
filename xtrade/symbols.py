"""
symbols.py — single source of truth for symbol metadata (tech-debt P1.3).

Replaces the asset-class heuristics that were scattered and inconsistent across
``levels._contract_size``, ``paper._price_decimals``, the backtest cost model,
and ``risk.sizing`` — the duplication that misclassified gold as FX (caught by
the regression harness) and mishandled JPY pairs (exposed by the institutional
baseline benchmark: USDJPY P/L was inflated ~150x because a JPY pip is 0.01 and
the quote currency is JPY, not USD).

One classifier; every other property derives from it.
"""
from __future__ import annotations


def _norm(symbol) -> str:
    return (symbol or "").upper().strip()


def asset_class(symbol) -> str:
    """``metal | rate | fx | fx_jpy | index | crypto``.

    Broker-renamed metals (e.g. ``GOLDm#``) are recognised. US Treasury yields
    (``US10Y`` / ``US30Y`` / ...) are ``rate``. Anything 6-char alpha is FX; a
    JPY quote currency makes it ``fx_jpy``.
    """
    s = _norm(symbol)
    if s.startswith(("XAU", "XAG", "GOLD", "SILVER")):
        return "metal"
    if s.startswith("US") and s.endswith("Y") and s[2:-1].isdigit():
        return "rate"                    # US Treasury yields: US10Y, US30Y, US02Y, ...
    if len(s) == 6 and s.isalpha():
        return "fx_jpy" if s[3:] == "JPY" else "fx"
    if (s in ("DXY", "USDX", "US30", "US100", "US500", "USOIL", "WTI")
            or s.endswith(("CASH#", "CASH", ".CASH"))):
        return "index"
    return "crypto"                      # BTC/ETH/... or unknown -> priced in units


def contract_size(symbol) -> float:
    """Units per 1.0 standard lot."""
    s = _norm(symbol)
    cls = asset_class(symbol)
    if cls == "metal":
        if s.startswith(("XAG", "SILVER")):
            return 5000.0
        # Broker "mini" gold (e.g. XM ``GOLDm#``) is 1 oz/lot — broker-verified
        # via MT5 ``trade_contract_size`` (a $1/oz move on 1.0 lot returns $1).
        # Standard XAU/GOLD stays 100 oz/lot.
        if s.startswith("GOLDM"):
            return 1.0
        return 100.0
    if cls in ("fx", "fx_jpy"):
        return 100000.0
    return 1.0                           # index / crypto / unknown -> size in units


def min_lot(symbol) -> float:
    """Broker minimum tradeable lot (MT5 ``volume_min``).

    Broker-verified for XM ``GOLDm#`` at **0.1** (a 0.1-oz minimum position).
    FX and standard instruments default to the 0.01 MT5 retail minimum.
    """
    s = _norm(symbol)
    if asset_class(symbol) == "metal" and s.startswith("GOLDM"):
        return 0.1
    return 0.01


def price_decimals(symbol) -> int:
    """Fill-price rounding precision. (Metals are 6-char-alpha like FX but must
    stay at 2 dp — the bug the harness caught.)"""
    cls = asset_class(symbol)
    if cls == "fx_jpy":
        return 3
    if cls == "fx":
        return 5
    if cls == "rate":
        return 3                         # yields shown as percent, e.g. 4.572
    return 2                             # metal / index / crypto


def pip_size(symbol) -> float:
    cls = asset_class(symbol)
    if cls == "fx_jpy":
        return 0.01
    if cls == "fx":
        return 0.0001
    if cls == "metal":
        return 0.1
    return 0.01


def quote_ccy(symbol) -> str:
    """Quote (right-hand) currency — drives the USD P/L conversion. Non-FX
    instruments (metals / crypto / indices) are priced in USD here."""
    s = _norm(symbol)
    if len(s) == 6 and s.isalpha():
        return s[3:]
    return "USD"


def usd_pnl_factor(symbol, price) -> float:
    """Multiplier that converts a raw ``price_move * lot * contract_size`` figure
    (denominated in the QUOTE currency) into **USD**.

    * USD-quoted (EURUSD, XAUUSD, BTC, ...) -> ``1.0`` (unchanged — every prior
      caller is byte-identical).
    * JPY-quoted (USDJPY, ...) -> ``1 / price`` : the JPY P/L divided by the
      USD/JPY rate, which for USDJPY *is* the price. This eradicates the ~150x
      USDJPY overstatement the baseline benchmark caught.
    """
    q = quote_ccy(symbol)
    if q == "USD":
        return 1.0
    if q == "JPY":
        try:
            p = float(price)
            return 1.0 / p if p else 1.0
        except (TypeError, ValueError):
            return 1.0
    return 1.0                           # other quote ccys (no majors here) -> ~1.0
