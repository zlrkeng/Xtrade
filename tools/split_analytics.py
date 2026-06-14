"""Split analytics.py into structure / zones / execution (Phase 3, Thrust 2).

The `analytics` panel is one ~1216-line render(). Its top-level structure is:
  structure  FIBONACCI + TD SEQUENTIAL          (before the detail expander)
  zones      one `with st.expander(...)` block  (EMA·ICT·Liquidity·VRVP·Volume·StopHunt)
  execution  SCENARIO + BATTLE + AI decision     (after the expander)

The only cross-cut is `_cached_vol_analysis` (produced in the zones expander,
consumed by the execution exec-summary). It is hoisted to ctx.cached_vol_analysis
(computed once in app.py), so execution reads it from ctx and the three modules
are fully independent. Bodies are sliced VERBATIM; symtable regenerates each
module's minimal a/ctx unpack; a byte-level faithfulness assert guards the cut.
"""
from __future__ import annotations

import ast
import builtins
import dataclasses
import symtable
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "xtrade" / "ui" / "panels" / "analytics.py"
PANELS = ROOT / "xtrade" / "ui" / "panels"
sys.path.insert(0, str(ROOT))
from xtrade.quant.analysis import Analysis            # noqa: E402
from xtrade.ui.panels.context import PanelContext     # noqa: E402

A_FIELDS = [f.name for f in dataclasses.fields(Analysis)]
A_SET = set(A_FIELDS)
CTX_ATTRS = [f.name for f in dataclasses.fields(PanelContext)]
CTX_MAP = {n: n for n in CTX_ATTRS}
CTX_MAP["_mt5_deals"] = "mt5_deals"
CTX_MAP["_cached_vol_analysis"] = "cached_vol_analysis"
CTX_SET = set(CTX_MAP)
BUILTINS = set(dir(builtins))

IMPORT_BLOCK = """from __future__ import annotations

import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go
from datetime import datetime, timedelta

from xtrade.ui.palette import C
from xtrade.ui.colors import colored, G, R, Cy, Y, Go, Ice, Gy
from xtrade.ui.markdown import md
from xtrade.quant.signals import gen_quick_edge, gen_one_line_summary
from xtrade.quant.probability import calc_prob_accuracy
from xtrade.quant.decision import ai_decision_engine
from xtrade.risk.metrics import calc_per_strategy_stats
from xtrade.risk.monte_carlo import bootstrap_simulation
from xtrade.quant.volume import calc_volume_all
from xtrade.engineering.persistence import load_log
from xtrade.config import DEFAULTS as _XT_DEFAULTS
import time
import MetaTrader5 as mt5
from xtrade.quant.analysis import Analysis
from xtrade.ui.panels.context import PanelContext
"""
IMPORT_NAMES = {
    "st", "pd", "np", "go", "datetime", "timedelta",
    "C", "colored", "G", "R", "Cy", "Y", "Go", "Ice", "Gy", "md",
    "gen_quick_edge", "gen_one_line_summary", "calc_prob_accuracy",
    "ai_decision_engine", "calc_per_strategy_stats", "bootstrap_simulation",
    "calc_volume_all", "load_log", "_XT_DEFAULTS", "time", "mt5",
    "Analysis", "PanelContext", "a", "ctx",
}


def all_globals(t, top=True):
    g = set()
    for s in t.get_symbols():
        ref = s.is_referenced() and not s.is_parameter() and not s.is_local()
        if ref and (top or not s.is_free()):
            g.add(s.get_name())
    for c in t.get_children():
        g |= all_globals(c, top=False)
    return g


def main() -> int:
    src = SRC.read_text(encoding="utf-8")
    lines = src.split("\n")
    tree = ast.parse(src)
    fn = next(n for n in ast.walk(tree)
              if isinstance(n, ast.FunctionDef) and n.name == "render")

    def stext(s):
        return "\n".join(lines[s.lineno - 1:s.end_lineno])

    exp = next(s for s in fn.body if "รายละเอียดเพิ่มเติม" in stext(s))
    fib = next(s for s in fn.body if "FIBONACCI" in stext(s))
    body_start, body_end = fib.lineno, fn.body[-1].end_lineno

    groups = {
        "structure": (body_start, exp.lineno - 1),
        "zones": (exp.lineno, exp.end_lineno),
        "execution": (exp.end_lineno + 1, body_end),
    }

    region = "\n".join(lines[body_start - 1:body_end])
    rebuilt = "\n".join("\n".join(lines[s - 1:e]) for s, e in groups.values())
    if rebuilt != region:
        print("FAITHFULNESS FAIL"); return 2

    any_unknown = False
    out = {}
    for m, (s, e) in groups.items():
        body = "\n".join(lines[s - 1:e])
        table = symtable.symtable("def render(a, ctx):\n" + body, "<p>", "exec")
        rf = next(c for c in table.get_children() if c.get_name() == "render")
        free = all_globals(rf)
        ua = [n for n in A_FIELDS if n in free]
        uc = [n for n in CTX_MAP if n in free]
        unknown = sorted(free - A_SET - CTX_SET - IMPORT_NAMES - BUILTINS)
        print(f"  {m:10s} lines={len(body.splitlines()):4d} a={len(ua):3d} ctx={len(uc):2d}"
              + (f"  UNKNOWN={unknown}" if unknown else ""))
        any_unknown = any_unknown or bool(unknown)
        pre = []
        if ua:
            pre.append("    # ── from the unified Analysis ──")
            pre += [f"    {n} = a.{n}" for n in ua]
        if uc:
            pre.append("    # ── from the dashboard context ──")
            pre += [f"    {n} = ctx.{CTX_MAP[n]}" for n in uc]
        out[m] = (
            f'"""{m.capitalize()} dashboard panel (Phase 3, Thrust 2).\n\n'
            f'Pure renderer over the unified Analysis ``a`` and PanelContext ``ctx``.\n'
            f'Body is verbatim from the former analytics.py monolith."""\n'
            + IMPORT_BLOCK
            + "\n\ndef render(a: Analysis, ctx: PanelContext) -> None:\n"
            + (f'    """{m.capitalize()} panel."""\n')
            + ("\n".join(pre) + "\n" if pre else "")
            + body + "\n"
        )

    if any_unknown:
        print("\nUNKNOWN names present — fix and re-run. Nothing written.")
        return 1
    for m in groups:
        (PANELS / f"{m}.py").write_text(out[m], encoding="utf-8")
    print(f"\nWROTE {len(groups)} modules: {', '.join(groups)}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
