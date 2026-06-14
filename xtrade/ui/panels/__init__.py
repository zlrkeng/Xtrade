"""Dashboard panels (Phase 3, Thrust 2).

Each panel is a pure ``render(analysis, ...)`` function: it reads fields off a
:class:`xtrade.quant.analysis.Analysis` and emits Streamlit widgets. Panels do
NO market computation — the unified :func:`xtrade.quant.analysis.analyze`
engine computes everything once, and every panel renders from that single
result. This is the incremental decomposition of the legacy ``app.py``
monolith: as each inline block moves here, app.py shrinks toward a thin
orchestrator (auth → sidebar → analyze → render panels).
"""
