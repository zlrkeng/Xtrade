"""UI team — inline color wrappers for HTML markdown.

Each helper takes text and returns a <span style="color:..."> wrapper.
"""
from __future__ import annotations

from xtrade.ui.palette import C


def colored(txt, col):
    return f"<span style='color:{col}'>{txt}</span>"


def G(t):  return colored(t, C["green"])
def R(t):  return colored(t, C["red"])
def Cy(t): return colored(t, C["cyan"])
def Y(t):  return colored(t, C["yellow"])
def Go(t): return colored(t, C["gold"])
def Ice(t): return colored(t, C["ice"])
def Gy(t): return colored(t, C["gray"])
