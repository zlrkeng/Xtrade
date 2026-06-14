# Xtrade dashboard — security

The dashboard **fires real trades**. Treat it like a trading terminal, not a
read-only report.

## Threat model

The Streamlit app exposes a FIRE button and an automated pipeline that route
orders to MetaTrader 5. Anyone who can reach the app and pass the login can
open and close real positions. The protections below assume a single trusted
operator on a trusted host.

## Controls in place

1. **Authentication** — `xtrade/ui/auth.py` gates the whole app behind a single
   shared secret, verified against a **PBKDF2-SHA256** hash (200k iterations)
   read from the environment. No password or hash is stored in the repo.

   ```bash
   python -m xtrade.ui.auth setpass        # prompts, prints the env line
   # then set, e.g. in your shell / service unit:
   #   XTRADE_DASHBOARD_PASSWORD_HASH=pbkdf2_sha256$200000$...$...
   #   XTRADE_DASHBOARD_USER=trader        # optional, defaults to "trader"
   ```
   Five failed attempts lock the form for 60s (in-session brute-force brake).

2. **Loopback binding by default** — `.streamlit/config.toml` binds the server
   to `127.0.0.1` and enables XSRF protection. The dashboard is **not** reachable
   from the LAN out of the box. (The previous default bound `0.0.0.0:8501` — any
   machine on the network could press FIRE.)

3. **No credentials in code** — MT5 attaches to the already-logged-in terminal;
   the codebase never reads broker credentials. Runtime state files
   (`*_trade_log.json`, `kill_switch_state.json`, …) are git-ignored and written
   `0o600` on POSIX via `engineering.secure_io`.

## Exposing the dashboard remotely (recommended setup)

Do **not** flip `address` to `0.0.0.0` and call it done — there is no TLS and a
single shared password is weak over the open network. Instead, keep the app on
loopback and put a reverse proxy in front:

```
Internet ──TLS──► NGINX (Let's Encrypt + Basic Auth / SSO) ──► 127.0.0.1:8501
```

- Terminate TLS at the proxy (Let's Encrypt).
- Add the proxy's own auth (HTTP Basic, or SSO via oauth2-proxy).
- Rate-limit and IP-allowlist at the proxy.
- Keep `enableXsrfProtection = true`.

This keeps the broker-facing surface on the host while the proxy owns transport
security and a second auth factor.

## What this does NOT protect against

- A determined attacker with host/network access (no TLS on the app itself).
- Filesystem read on the host (the password hash allows offline brute-force of
  a weak password — use a strong one).
- Memory inspection on the host.
