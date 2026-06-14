"""UI page-chrome tests (Section 3).

The actual ``st.set_page_config`` / ``st.markdown`` calls can't run in a
unit test, but ``render_css()`` is a pure function and is what we care
about — make sure it produces well-formed CSS with the palette substituted.
"""
from __future__ import annotations

import sys

from tests._helpers import TestRunner
from xtrade.ui.page import render_css
from xtrade.ui.palette import C


def main():
    r = TestRunner("page")

    css = render_css()
    r.case("render_css returns non-empty string",
           condition=isinstance(css, str) and len(css) > 100)
    r.case("CSS opens with <style>",
           condition="<style>" in css)
    r.case("CSS closes with </style>",
           condition="</style>" in css)

    # Palette substitution — every color in C should appear in the CSS at
    # least once for the values we actually reference in the template.
    referenced = ["bg", "white", "ice", "green", "red", "yellow", "gold",
                  "buy", "sell", "neutral", "cyan"]
    for key in referenced:
        r.case(f"palette[{key}] = {C[key]!r} appears in rendered CSS",
               condition=C[key] in css)

    # No leftover {placeholder} braces
    r.case("no unresolved {placeholder} in CSS",
           condition=("{" + "bg" + "}" not in css
                      and "{" + "ice" + "}" not in css))

    return r.finish()


if __name__ == "__main__":
    sys.exit(main())
