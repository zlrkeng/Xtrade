"""UI team — small legend / mode-description strings shown in the dashboard."""
from __future__ import annotations


def get_defs_string(adr_cv, lookback):
    """Produce the dashboard's 'definitions' legend string."""
    mode = "TOUCH" if adr_cv > 0 else "ALL"
    auto = "AUTO" if adr_cv > 0 else "MANUAL"
    return f"p=Prob {mode} · {auto}"
