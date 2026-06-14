"""Dashboard authentication tests (Section 3).

The Streamlit-rendering paths can't be exercised in a unit test, but the
underlying primitives can:
- ``hash_password`` / ``verify_password`` PBKDF2-SHA256 round-trip
- Malformed hash strings reject without raising
- ``load_auth_config`` reads env vars (with explicit override for testing)
- ``is_locked_out`` rate-limit logic (pure function, fully testable)
- CLI entry points (hash, verify) round-trip and exit cleanly
"""
from __future__ import annotations

import io
import sys
from contextlib import redirect_stderr, redirect_stdout

from tests._helpers import TestRunner
from xtrade.ui.auth import (
    DEFAULT_USER, ENV_HASH, ENV_USER, HASH_PREFIX, LOCKOUT_SEC, MAX_ATTEMPTS,
    AuthConfig, _cli, hash_password, is_locked_out, load_auth_config,
    verify_password,
)


def main():
    r = TestRunner("auth")

    # ─── hash_password / verify_password round-trip ──────────────────────────
    h = hash_password("hunter22")
    r.case("hash starts with pbkdf2_sha256$",
           condition=h.startswith(HASH_PREFIX + "$"))
    r.case("hash has 4 dollar-separated fields",
           got=len(h.split("$")), expected=4)
    r.case("verify accepts correct password",
           condition=verify_password("hunter22", h))
    r.case("verify rejects wrong password",
           condition=not verify_password("wrong", h))
    r.case("verify rejects empty password",
           condition=not verify_password("", h))
    r.case("verify rejects empty stored",
           condition=not verify_password("hunter22", ""))

    # Salt randomness: two hashes of the same password differ
    h2 = hash_password("hunter22")
    r.case("two hashes of the same password differ (salt randomness)",
           condition=h != h2)
    r.case("but both verify against the same password",
           condition=verify_password("hunter22", h) and verify_password("hunter22", h2))

    # Empty / null inputs
    raised = False
    try:
        hash_password("")
    except ValueError:
        raised = True
    r.case("hash_password('') raises ValueError", condition=raised)

    # Malformed stored hash — reject gracefully (no exception)
    for bad in ("", "not-a-hash", "pbkdf2_sha256$wrong", "pbkdf2_sha256$100$xx$yy",
                "pbkdf2_sha256$abc$def$ghi", "wrongalg$100$abc$def"):
        r.case(f"verify rejects malformed stored: {bad!r}",
               condition=not verify_password("hunter22", bad))

    # ─── load_auth_config ───────────────────────────────────────────────────
    cfg = load_auth_config(env={})
    r.case("empty env: configured=False",
           condition=not cfg.configured)
    r.case("empty env: user defaults to DEFAULT_USER",
           got=cfg.user, expected=DEFAULT_USER)

    cfg = load_auth_config(env={ENV_HASH: h, ENV_USER: "alice"})
    r.case("env set: configured=True", condition=cfg.configured)
    r.case("env set: user from env", got=cfg.user, expected="alice")
    r.case("env set: hash from env", got=cfg.password_hash, expected=h)

    # ─── Rate limit ─────────────────────────────────────────────────────────
    locked, _ = is_locked_out(failed_attempts=0, last_failure_ts=0.0)
    r.case("0 failures: not locked", condition=not locked)

    locked, _ = is_locked_out(failed_attempts=MAX_ATTEMPTS - 1,
                                last_failure_ts=0.0)
    r.case(f"{MAX_ATTEMPTS-1} failures (below threshold): not locked",
           condition=not locked)

    # At the threshold, lockout begins
    locked, remaining = is_locked_out(failed_attempts=MAX_ATTEMPTS,
                                        last_failure_ts=1000.0,
                                        now=1000.0 + 10)
    r.case(f"{MAX_ATTEMPTS} failures within window: locked",
           condition=locked)
    r.case("lockout remaining is positive",
           condition=remaining > 0)
    r.case("lockout remaining ≤ LOCKOUT_SEC",
           condition=remaining <= LOCKOUT_SEC)

    # After LOCKOUT_SEC elapses, lockout clears
    locked, _ = is_locked_out(failed_attempts=MAX_ATTEMPTS,
                                last_failure_ts=1000.0,
                                now=1000.0 + LOCKOUT_SEC + 1)
    r.case("lockout expires after LOCKOUT_SEC",
           condition=not locked)

    # ─── CLI ─────────────────────────────────────────────────────────────────
    # `hash --password X` round-trips through verify
    out = io.StringIO()
    with redirect_stdout(out):
        exit_code = _cli(["hash", "--password", "supersecret"])
    r.case("CLI hash exits 0", got=exit_code, expected=0)
    cli_hash = out.getvalue().strip()
    r.case("CLI hash output verifies",
           condition=verify_password("supersecret", cli_hash))

    # `verify <hash> --password <correct>` exits 0
    out = io.StringIO()
    with redirect_stdout(out):
        exit_code = _cli(["verify", cli_hash, "--password", "supersecret"])
    r.case("CLI verify with correct password exits 0",
           got=exit_code, expected=0)
    r.case("CLI verify prints 'ok'",
           condition="ok" in out.getvalue().lower())

    # `verify <hash> --password <wrong>` exits 1
    out = io.StringIO()
    with redirect_stdout(out):
        exit_code = _cli(["verify", cli_hash, "--password", "wrong"])
    r.case("CLI verify with wrong password exits 1",
           got=exit_code, expected=1)
    r.case("CLI verify with wrong password prints FAIL",
           condition="fail" in out.getvalue().lower())

    # `hash` without --password exits 2
    err = io.StringIO()
    with redirect_stderr(err):
        exit_code = _cli(["hash"])
    r.case("CLI hash without --password exits 2",
           got=exit_code, expected=2)

    # Help is 0
    out = io.StringIO()
    with redirect_stdout(out):
        exit_code = _cli([])
    r.case("CLI no-args prints usage and exits 0",
           condition=(exit_code == 0 and "Usage:" in out.getvalue()))

    # Unknown command
    err = io.StringIO()
    with redirect_stderr(err):
        exit_code = _cli(["bogus"])
    r.case("CLI unknown command exits 2",
           got=exit_code, expected=2)

    return r.finish()


if __name__ == "__main__":
    sys.exit(main())
