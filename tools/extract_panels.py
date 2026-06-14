"""One-shot mechanical extraction of app.py's rendering panels (Phase 3, Thrust 2).

Slices the post-``render_header`` region of the ``if True:`` dashboard block into
cohesive panel modules under ``xtrade/ui/panels/``, each a pure ``render(a, ctx)``.
The slicing copies ACTUAL source lines (verbatim bodies — zero transcription
drift) and ``symtable`` computes each panel's free names to generate a minimal
``a``/``ctx`` unpack preamble. Safety:

  * Faithfulness: the concatenation of all panel bodies must equal the original
    region byte-for-byte (asserted).
  * Completeness: any free name not resolvable from Analysis fields, PanelContext
    fields, the shared imports, or builtins is reported as UNKNOWN and the script
    refuses to write — so missing deps surface BEFORE app.py is touched.

Re-runnable: until a clean run, app.py is left untouched.
"""
from __future__ import annotations

import ast
import builtins
import dataclasses
import symtable
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "app.py"
PANELS = ROOT / "xtrade" / "ui" / "panels"

sys.path.insert(0, str(ROOT))
from xtrade.quant.analysis import Analysis  # noqa: E402

A_FIELDS = [f.name for f in dataclasses.fields(Analysis)]
A_SET = set(A_FIELDS)

# PanelContext fields (bare-name -> ctx attribute). Most map 1:1; a couple differ.
from xtrade.ui.panels.context import PanelContext  # noqa: E402
CTX_ATTRS = [f.name for f in dataclasses.fields(PanelContext)]
CTX_MAP = {name: name for name in CTX_ATTRS}
CTX_MAP["_mt5_deals"] = "mt5_deals"   # body uses _mt5_deals; ctx exposes mt5_deals
CTX_SET = set(CTX_MAP)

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
BUILTINS = set(dir(builtins))

# Ordered (substring, module) markers. A statement whose source contains the
# substring switches the current module. Everything before the first marker is
# the "overview" module.
MARKERS = [
    ("ATLAS — ", "probability"),
    ("MATRIX — ", "probability"),
    ("FIBONACCI v3", "analytics"),
    ("POSITIONS (", "reporting"),
    ("TRADE HISTORY", "reporting"),
]
MODULE_ORDER = ["overview", "probability", "analytics", "reporting"]


def main() -> int:
    src = APP.read_text(encoding="utf-8")
    lines = src.split("\n")
    tree = ast.parse(src)

    # Find the `if True:` block whose body calls render_header.
    def calls_render_header(stmts):
        for s in stmts:
            if (isinstance(s, ast.Expr) and isinstance(s.value, ast.Call)
                    and isinstance(s.value.func, ast.Name)
                    and s.value.func.id == "render_header"):
                return s
        return None

    if_block = hdr = None
    for node in ast.walk(tree):
        if isinstance(node, ast.If) and isinstance(node.test, ast.Constant) and node.test.value is True:
            h = calls_render_header(node.body)
            if h is not None:
                if_block, hdr = node, h
                break
    assert if_block is not None, "could not find the `if True:` dashboard block"

    panel_stmts = [s for s in if_block.body if s.lineno > hdr.end_lineno]
    assert panel_stmts, "no panel statements after render_header"
    region_start = hdr.end_lineno + 1                 # 1-based, inclusive
    region_end = panel_stmts[-1].end_lineno           # 1-based, inclusive

    # Group statements into modules (contiguous partition by marker).
    groups = {m: [] for m in MODULE_ORDER}
    cur = "overview"
    for s in panel_stmts:
        s_src = "\n".join(lines[s.lineno - 1:s.end_lineno])
        for sub, mod in MARKERS:
            if sub in s_src:
                cur = mod
                break
        groups[cur].append(s)

    # Contiguous line partition: each module owns [prev_end+1 .. its_last_end].
    used_modules = [m for m in MODULE_ORDER if groups[m]]
    bodies, calls, reports = {}, [], []
    prev_end = region_start - 1
    for m in used_modules:
        last_end = groups[m][-1].end_lineno
        start = prev_end + 1
        body = "\n".join(lines[start - 1:last_end])
        bodies[m] = body
        prev_end = last_end

    # Faithfulness: bodies (in order) reconstruct the region exactly.
    region_text = "\n".join(lines[region_start - 1:region_end])
    rebuilt = "\n".join(bodies[m] for m in used_modules)
    if rebuilt != region_text:
        print("FAITHFULNESS FAIL: rebuilt region != original region"); return 2

    # Per-module free-name analysis + module generation (in memory).
    any_unknown = False
    module_files = {}
    for m in used_modules:
        body = bodies[m]
        st_code = "def render(a, ctx):\n" + body
        try:
            table = symtable.symtable(st_code, "<panel>", "exec")
            fn = next(c for c in table.get_children() if c.get_name() == "render")
        except SyntaxError as e:
            print(f"[{m}] SYNTAX ERROR in sliced body: {e}"); return 2

        def all_globals(t, top=True):
            g = set()
            for s in t.get_symbols():
                ref = s.is_referenced() and not s.is_parameter() and not s.is_local()
                if ref and (top or not s.is_free()):
                    g.add(s.get_name())
            for c in t.get_children():
                g |= all_globals(c, top=False)
            return g

        free = all_globals(fn)
        unpack_a = [n for n in A_FIELDS if n in free]
        unpack_ctx = [n for n in CTX_MAP if n in free]
        unknown = sorted(free - A_SET - CTX_SET - IMPORT_NAMES - BUILTINS)
        reports.append((m, len(body.split(chr(10))), len(unpack_a), len(unpack_ctx), unknown))
        if unknown:
            any_unknown = True
        pre = []
        if unpack_a:
            pre.append("    # ── from the unified Analysis ──")
            pre += [f"    {n} = a.{n}" for n in unpack_a]
        if unpack_ctx:
            pre.append("    # ── from the dashboard context ──")
            pre += [f"    {n} = ctx.{CTX_MAP[n]}" for n in unpack_ctx]
        doc = f'    """{m.capitalize()} panel(s). Extracted verbatim from the app.py monolith."""'
        module_files[m] = (
            f'"""{m.capitalize()} dashboard panel(s) (Phase 3, Thrust 2).\n\n'
            f"Pure renderer: reads the unified Analysis ``a`` and the PanelContext\n"
            f'``ctx``; no market computation. Body is verbatim from app.py."""\n'
            + IMPORT_BLOCK
            + f"\n\ndef render(a: Analysis, ctx: PanelContext) -> None:\n"
            + doc + "\n"
            + ("\n".join(pre) + "\n" if pre else "")
            + body + "\n"
        )
        calls.append(f"    render_{m}(A, ctx)")

    print("=== extraction report ===")
    for m, nlines, na, nc, unknown in reports:
        flag = f"  UNKNOWN={unknown}" if unknown else ""
        print(f"  {m:12s} lines={nlines:4d} a={na:3d} ctx={nc:2d}{flag}")
    if any_unknown:
        print("\nUNKNOWN free names present — fix IMPORT_BLOCK/PanelContext and re-run. app.py untouched.")
        return 1

    total_binds = sum(na + nc for _, _, na, nc, _ in reports)
    if total_binds == 0:
        print("\nNo a/ctx bindings detected — aborting as a detection-bug guard. app.py untouched.")
        return 3

    # Write panel modules.
    for m in used_modules:
        (PANELS / f"{m}.py").write_text(module_files[m], encoding="utf-8")

    # Rewrite app.py: head + panel imports, then ctx build + render calls replace region.
    head = lines[:region_start - 1]
    tail = lines[region_end:]
    imp_anchor = "from xtrade.ui.panels.header import render_header"
    new_head = []
    for ln in head:
        new_head.append(ln)
        if ln.strip() == imp_anchor:
            new_head.append("from xtrade.ui.panels.context import PanelContext")
            for m in used_modules:
                new_head.append(f"from xtrade.ui.panels.{m} import render as render_{m}")

    SRC = {"mt5_deals": "_mt5_deals", "positions": "get_positions()"}
    ctx_kwargs = ", ".join(
        f"{f.name}=" + SRC.get(f.name, f.name)
        for f in dataclasses.fields(PanelContext)
    )
    ctx_build = [
        "    # Phase 3: explicit panel context replaces the globals() bridge.",
        f"    ctx = PanelContext({ctx_kwargs})",
    ]
    new_app = "\n".join(new_head + ctx_build + calls + tail)
    APP.write_text(new_app, encoding="utf-8")
    print(f"\nWROTE {len(used_modules)} panel modules + rewrote app.py "
          f"(region lines {region_start}-{region_end} -> {len(calls)} render calls).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
