"""Streamlit dashboard authentication.

Threat model
------------
The dashboard binds ``0.0.0.0:8501`` by default — anyone on the LAN can
press FIRE. This module gates the dashboard behind a single shared-secret
password verified against a PBKDF2-SHA256 hash stored in the environment
variable ``XTRADE_DASHBOARD_PASSWORD_HASH``.

This is **basic LAN-level protection**, not enterprise SSO. It protects
against:
    - Casual / accidental access from another machine on the network
    - A second user on the host accidentally clicking FIRE
    - An attacker scanning for open Streamlit ports

It does NOT protect against:
    - A determined attacker with network access to the host (no TLS)
    - Memory inspection on the host
    - A user who already has filesystem read on the host (the hash IS
      sufficient for offline brute-force of weak passwords)

For production deployments, run the dashboard behind a reverse proxy with
TLS and use that proxy's auth instead — see ``docs/SECURITY.md`` for the
recommended setup (NGINX + basic auth + Let's Encrypt).

Storage format
--------------
The env var value is a single string::

    pbkdf2_sha256$<iterations>$<salt_hex>$<hash_hex>

Generate a fresh hash with the CLI::

    python -m xtrade.ui.auth setpass
    # Prompts for the password and prints the hash to set on env.

    python -m xtrade.ui.auth hash --password mysecret
    # Non-interactive variant; useful for scripts. Avoid shell history!

Verification path
-----------------
:func:`require_auth` is called once at the top of ``app.py`` after
``st.set_page_config``. If the user isn't authenticated yet it renders a
login form, calls ``st.stop()``, and returns control on the next rerun
once credentials match. On success the session state flag persists for
the lifetime of the Streamlit session (per-tab).

Rate limiting
-------------
Five failed attempts within the same session lock the form for 60s. This
slows an in-tab brute-force; combined with a strong password it raises the
brute-force cost meaningfully without blocking the legitimate user behind
a captcha.
"""
from __future__ import annotations

import getpass
import hashlib
import hmac
import os
import secrets
import sys
import time
from dataclasses import dataclass
from typing import Optional


# ─── Hashing primitives ──────────────────────────────────────────────────────

PBKDF2_ITERATIONS = 200_000
PBKDF2_DIGEST = "sha256"
HASH_PREFIX = "pbkdf2_sha256"

# Env var conventions
ENV_USER = "XTRADE_DASHBOARD_USER"
ENV_HASH = "XTRADE_DASHBOARD_PASSWORD_HASH"
DEFAULT_USER = "trader"

# Rate-limit defaults
MAX_ATTEMPTS = 5
LOCKOUT_SEC = 60


def hash_password(password: str, *,
                   iterations: int = PBKDF2_ITERATIONS,
                   salt: Optional[bytes] = None) -> str:
    """Hash ``password`` with PBKDF2-SHA256 and a fresh random salt.

    Returns the serialized hash string suitable for ``XTRADE_DASHBOARD_PASSWORD_HASH``.
    """
    if not password:
        raise ValueError("password must be non-empty")
    if salt is None:
        salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac(PBKDF2_DIGEST, password.encode("utf-8"),
                              salt, iterations)
    return f"{HASH_PREFIX}${iterations}${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    """Constant-time PBKDF2-SHA256 verification.

    Returns True iff ``password`` recomputes the same hash as ``stored``.
    Returns False (without raising) on malformed ``stored``.
    """
    if not password or not stored:
        return False
    parts = stored.split("$")
    if len(parts) != 4 or parts[0] != HASH_PREFIX:
        return False
    try:
        iterations = int(parts[1])
        salt = bytes.fromhex(parts[2])
        expected = bytes.fromhex(parts[3])
    except (ValueError, TypeError):
        return False
    dk = hashlib.pbkdf2_hmac(PBKDF2_DIGEST, password.encode("utf-8"),
                              salt, iterations)
    return hmac.compare_digest(dk, expected)


# ─── Env-var helpers ─────────────────────────────────────────────────────────

@dataclass
class AuthConfig:
    user: str
    password_hash: Optional[str]

    @property
    def configured(self) -> bool:
        return bool(self.password_hash)


def load_auth_config(env: Optional[dict] = None) -> AuthConfig:
    """Read dashboard credentials from ``env`` (defaults to ``os.environ``)."""
    e = env if env is not None else os.environ
    return AuthConfig(
        user=e.get(ENV_USER, DEFAULT_USER),
        password_hash=e.get(ENV_HASH) or None,
    )


# ─── Rate limiting (pure helper — no streamlit dependency) ───────────────────

def is_locked_out(failed_attempts: int, last_failure_ts: float,
                  *, now: Optional[float] = None,
                  max_attempts: int = MAX_ATTEMPTS,
                  lockout_sec: int = LOCKOUT_SEC) -> tuple[bool, float]:
    """Return ``(locked, seconds_remaining)`` based on attempt history.

    Pure function — testable without Streamlit. ``now`` is a test seam.
    """
    if failed_attempts < max_attempts:
        return False, 0.0
    t = now if now is not None else time.time()
    elapsed = t - last_failure_ts
    if elapsed >= lockout_sec:
        return False, 0.0
    return True, lockout_sec - elapsed


# ─── Streamlit gate ──────────────────────────────────────────────────────────

def require_auth(*, env: Optional[dict] = None) -> None:
    """Halt the page until the user has authenticated.

    On first render: shows the login form, calls ``st.stop()``. On submit:
    increments ``session_state.auth_failed`` on bad credentials (with
    rate-limit lockout after MAX_ATTEMPTS) or sets ``auth_ok=True`` and
    reruns.

    Idempotent — safe to call once at the top of every Streamlit script.
    """
    # Lazy import so this module is testable in a non-streamlit env
    import streamlit as st

    cfg = load_auth_config(env)
    if not cfg.configured:
        st.error(
            "🔒 Dashboard authentication is NOT configured.\n\n"
            f"Set the environment variable **{ENV_HASH}** before "
            "starting Streamlit. Generate the hash with:\n\n"
            "```\npython -m xtrade.ui.auth setpass\n```\n"
            "Optionally override the username via **XTRADE_DASHBOARD_USER** "
            f"(default: `{DEFAULT_USER}`)."
        )
        st.stop()
        return

    if st.session_state.get("auth_ok"):
        # Optional logout button visible only after auth.
        _render_logout_widget()
        return

    # Initialize attempt counters
    st.session_state.setdefault("auth_failed", 0)
    st.session_state.setdefault("auth_last_failure", 0.0)

    locked, remaining = is_locked_out(
        st.session_state["auth_failed"],
        st.session_state["auth_last_failure"],
    )

    st.markdown("### 🔒 Sign in")
    if locked:
        st.error(
            f"Too many failed attempts. Locked out for "
            f"{int(remaining) + 1}s. Refresh the page to retry."
        )
        st.stop()
        return

    with st.form("xtrade_login", clear_on_submit=False):
        username = st.text_input("Username", value=cfg.user)
        password = st.text_input("Password", type="password", value="")
        submitted = st.form_submit_button("Sign in")

    if submitted:
        user_ok = (username == cfg.user)
        pass_ok = verify_password(password, cfg.password_hash or "")
        if user_ok and pass_ok:
            st.session_state["auth_ok"] = True
            st.session_state["auth_user"] = username
            st.session_state["auth_failed"] = 0
            st.session_state["auth_last_failure"] = 0.0
            st.rerun()
        else:
            st.session_state["auth_failed"] = (
                st.session_state.get("auth_failed", 0) + 1
            )
            st.session_state["auth_last_failure"] = time.time()
            remaining_attempts = MAX_ATTEMPTS - st.session_state["auth_failed"]
            if remaining_attempts > 0:
                st.error(f"Sign-in failed. {remaining_attempts} attempts remaining.")
            else:
                st.error(
                    f"Sign-in failed. Locked for {LOCKOUT_SEC}s after "
                    f"{MAX_ATTEMPTS} failures."
                )

    st.stop()


def _render_logout_widget() -> None:
    """Sidebar logout button. Sits at the bottom of the sidebar."""
    import streamlit as st
    with st.sidebar:
        if st.button("🔓 Sign out", help="End the dashboard session"):
            for k in ("auth_ok", "auth_user", "auth_failed", "auth_last_failure"):
                if k in st.session_state:
                    del st.session_state[k]
            st.rerun()


# ─── CLI ─────────────────────────────────────────────────────────────────────

def _cli(argv: Optional[list] = None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    if not argv or argv[0] in ("-h", "--help", "help"):
        print("Usage:")
        print("  python -m xtrade.ui.auth setpass")
        print("      Prompt for a password and print the hash to set on")
        print("      XTRADE_DASHBOARD_PASSWORD_HASH.")
        print("  python -m xtrade.ui.auth hash --password <pwd>")
        print("      Non-interactive variant. Avoid shell history!")
        print("  python -m xtrade.ui.auth verify <hash> --password <pwd>")
        print("      Confirm a hash matches a password (debugging).")
        return 0

    cmd = argv[0]
    if cmd == "setpass":
        try:
            p1 = getpass.getpass("Dashboard password: ")
            p2 = getpass.getpass("Confirm: ")
        except (EOFError, KeyboardInterrupt):
            print("\naborted.", file=sys.stderr)
            return 130
        if p1 != p2:
            print("Passwords did not match.", file=sys.stderr)
            return 1
        if len(p1) < 8:
            print("Refusing to hash: password must be ≥ 8 characters.",
                  file=sys.stderr)
            return 1
        h = hash_password(p1)
        print()
        print("Add this to your environment (e.g. .env, systemd unit, shell rc):")
        print()
        print(f"  {ENV_HASH}={h}")
        print()
        print(f"Optional: {ENV_USER}=<custom username> "
              f"(default: {DEFAULT_USER})")
        return 0

    if cmd == "hash":
        # Parse --password=X or --password X
        password = None
        for i, arg in enumerate(argv[1:], start=1):
            if arg.startswith("--password="):
                password = arg.split("=", 1)[1]
                break
            if arg == "--password" and i + 1 < len(argv):
                password = argv[i + 1]
                break
        if not password:
            print("missing --password", file=sys.stderr)
            return 2
        print(hash_password(password))
        return 0

    if cmd == "verify":
        if len(argv) < 2:
            print("missing hash", file=sys.stderr)
            return 2
        stored = argv[1]
        password = None
        for i, arg in enumerate(argv[2:], start=2):
            if arg.startswith("--password="):
                password = arg.split("=", 1)[1]
                break
            if arg == "--password" and i + 1 < len(argv):
                password = argv[i + 1]
                break
        if not password:
            print("missing --password", file=sys.stderr)
            return 2
        ok = verify_password(password, stored)
        print("ok" if ok else "FAIL")
        return 0 if ok else 1

    print(f"Unknown command: {cmd}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(_cli())
