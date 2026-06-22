"""P3.6 post-fire audit — independently verify SL placement + lot sizing on a
live structural-SL execution. READ-ONLY: loads the trade log, recomputes, prints.
Places no orders, writes nothing.

Usage (run from C:\\Xtrade):
    python tools\\audit_structural_fire.py                # audits the most recent BUY/SELL
    python tools\\audit_structural_fire.py 123456789      # audits a specific ticket
    python tools\\audit_structural_fire.py 123456789 1000 # + balance-at-trade override
"""
import sys
from xtrade.config import Settings, DEFAULTS
from xtrade.engineering.persistence import load_log
from xtrade.workflow.pipeline import phase1_data_preparation
from xtrade.quant.analysis import analyze
from xtrade.risk.stops import calc_structural_stop
from xtrade.risk.sizing import lot_size_calc
from xtrade import symbols

SYMBOL = "GOLDm#"
s = Settings()
ticket = int(sys.argv[1]) if len(sys.argv) > 1 else None
bal_override = float(sys.argv[2]) if len(sys.argv) > 2 else None

# ── pick the trade ────────────────────────────────────────────────────────────
log = load_log(DEFAULTS.trade_log_file) or []
trades = [t for t in log if isinstance(t, dict) and "entry" in t and "sl" in t
          and t.get("signal") in ("BUY", "SELL")]
if not trades:
    print("No executed BUY/SELL trades in the log yet — nothing to audit."); sys.exit(0)
print("Recent directional trades (newest last):")
for t in trades[-5:]:
    print(f"  #{t.get('ticket')}  {t.get('ts')}  {t['signal']}  entry={t['entry']}  "
          f"sl={t['sl']}  lot={t['lot']}")
rec = (next((t for t in trades if int(t.get("ticket", -1)) == ticket), None)
       if ticket else trades[-1])
if rec is None:
    print(f"\nticket {ticket} not found."); sys.exit(1)

entry, sl, lot, sig = float(rec["entry"]), float(rec["sl"]), float(rec["lot"]), rec["signal"]
sl_dist = abs(entry - sl)
print(f"\n=== AUDIT  #{rec.get('ticket')}  {rec.get('ts')}  {sig} ===")
print(f"  logged: entry={entry}  sl={sl}  tp={rec.get('tp')}  lot={lot}  |  SL distance={sl_dist:.2f}")

# ── live balance + broker lot step (best-effort) ───────────────────────────────
bal, step, vmin, vmax = s.account_balance, 0.01, symbols.min_lot(SYMBOL), 10.0
try:
    import MetaTrader5 as mt5
    from xtrade.engineering.mt5_client import ensure_mt5
    if ensure_mt5():
        ai = mt5.account_info()
        if ai:
            bal = float(ai.balance)
        si = mt5.symbol_info(SYMBOL)
        if si:
            step, vmin, vmax = si.volume_step, si.volume_min, si.volume_max
except Exception:
    pass
if bal_override is not None:
    bal = bal_override
print(f"  balance={bal} (override-able)  risk_percent={s.risk_percent}%  lot_step={step}")

# ── [1] LOT-SIZING INTEGRITY (exact, off the logged entry/sl) ──────────────────
cs = symbols.contract_size(SYMBOL); uf = symbols.usd_pnl_factor(SYMBOL, entry); ml = symbols.min_lot(SYMBOL)
raw = lot_size_calc(entry, sl, account_balance=bal, risk_percent=s.risk_percent,
                    contract_size=cs, usd_factor=uf, min_lot=ml)
rounded = round(max(vmin, min(vmax, round(raw / step) * step)), 2)
implied = sl_dist * lot * cs * uf
print("\n[1] LOT-SIZING INTEGRITY")
print(f"    contract_size={cs}  usd_factor={uf}  min_lot={ml}")
print(f"    recomputed lot = {raw} -> broker-rounded {rounded}   |   logged lot = {lot}   "
      f"|   MATCH = {abs(rounded - lot) <= step + 1e-9}")
print(f"    implied $risk-at-stop = {implied:.2f}  ({implied / bal * 100:.2f}% of balance; target {s.risk_percent}%)")
print("    note: lot was sized off the H4-close entry, not the fill tick — a small")
print("          spread-sized gap vs the logged fill entry is expected.")

# ── [2] SL PLACEMENT — floor + ATR classification (ATR recomputed at audit time) ─
data = phase1_data_preparation(SYMBOL, Settings())
a = analyze(df_h4=data.df_h4, df_d=data.df_d, df_w=data.df_w, df_m=data.df_m,
            current_price=entry, settings=Settings())
atrf = a.atr_floor; floor = 0.5 * atrf
ratio = sl_dist / atrf if atrf else float("nan")
print("\n[2] SL PLACEMENT — floor + ATR classification")
print(f"    atr_floor(now)={atrf:.2f}   ATR-stop distance={atrf:.2f}   0.5xATR floor={floor:.2f}")
print(f"    logged SL distance={sl_dist:.2f}   ratio-to-ATR={ratio:.2f}   "
      f"FLOOR RESPECTED (>=0.5xATR) = {sl_dist >= floor - 1e-6}")
if abs(sl_dist - atrf) <= 0.03 * atrf:
    print("    => ~ATR stop: structural override did NOT move the SL (or fell back to ATR).")
elif sl_dist < atrf:
    print("    => STRUCTURAL override fired — SL tighter than ATR (intended).")
else:
    print("    => SL WIDER than ATR (!) — investigate; structural SL should sit at the protective level.")
print("    note: ATR is recomputed now; run promptly after the fire for a crisp ratio.")

# ── [3] CURRENT structural read (context; market has moved since the fire) ──────
ss = calc_structural_stop(entry, sig, a.ict_zones, a.ms, atrf)
print("\n[3] CURRENT structural read (context only — zones recomputed at audit time)")
print(f"    calc_structural_stop: valid={ss['valid']}  sl={ss['sl']}  basis={ss['sl_basis']}  "
      f"rr={ss['rr']}  risk={ss['risk']}  floored={ss['floored']}")
print(f"    |logged sl - current structural sl| = {abs(sl - ss['sl']):.2f}")
