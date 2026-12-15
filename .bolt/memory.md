# Project memory

## Product intent & audience

- Crypto/forex autotrading web app placing orders on exchanges (primary: Bybit) via a trading bot; MT5 advisor exists as an alternative executor.
- Single owner/operator managing live trading from an admin-style dashboard (Autotrade page with Bybit panel: proxy settings, "Check connection").
- New subsystem: 24/7 AI watchdog (background worker) that monitors system health, applies safe auto-fixes, sends Telegram alerts, and periodically requests AI profit-tuning advice.

## Brand personality & voice

- Functional, technical troubleshooting tone; UI copy includes Russian-language error messages (e.g., proxy connection failure text), suggesting a Russian-speaking end user.

## Visual design & UX direction

- Utilitarian admin dashboard layout; Bybit configuration panel on the Autotrade page (proxy credentials `http://user:pass@host:port`, connection-check button reporting wallet balance on success).
- New Watchdog panel on the Autotrade page, placed under the Margin Call guard: live connection status/balance, on/off switches for monitoring and AI advice, "Ask for advice now" button, latest AI advice display.
- Codebase patterns: Panel primitive on Autotrade page render area; backend alert/assistant loop patterns in `server.py`; core modules access `db` collections.

## Decisions, constraints & rationale

- All Bybit API traffic (orders, wallet checks, testnet executor) routed through HTTP proxy because Bybit blocks the hosting server's country; proxy configured in app settings, not hardcoded. Prior proxy lease died (refused all connections), causing an order outage; fix path: working proxy (VPS in Germany/NL viable) + sign Bybit agreement (error 110126), verify via "Check connection".
- MT5 executor path requires a connected MT5 terminal with Algo Trading enabled.
- Watchdog design decisions:
  - Checks every minute: executor connection, rejected/skipped-order spike (last hour), no signals in 24h while trading on, executor last-order error (e.g., Bybit agreement error).
  - Safe auto-fixes only: cleans up orders hanging from finished trades, cancels stale test orders; never trades or touches live positions autonomously.
  - Telegram alerts: once per incident (no spam) plus recovery messages; reuses existing Telegram connection.
  - AI advice every 6 hours: read-only, secrets-free snapshot (settings, engine params, balance, recent orders, backtest-as-in-autotrade) sent to the built-in AI (Ollama); returns 3–5 tuning recommendations, sent to Telegram and stored in app.
  - Watchdog starts 3 minutes after boot to let executors settle.
  - If Ollama is unreachable, monitoring/alerting continues; only advice is skipped and retried next cycle.
- Backend: new `watchdog.py` module wired into `server.py` startup and API routes for the panel; `_state_doc` made properly async (was sync wrapper over async call).
- Deployment: production frontend at `https://frontend-production-79d60db3.up.railway.app/` (Railway); frontend and backend healthy.

## Open questions & assumptions

- Assumed Bybit executor is the active one; MT5 advisor role/config unverified.
- Unresolved: whether user has replaced the proxy and signed the Bybit agreement; whether orders flow afterward.
- Whether testnet executor shares the same proxy dependency (code suggests yes) — confirm after proxy replacement.
- Watchdog unverified in live conditions (no DB in sandbox; pytest skipped) — first real run happens post-deploy; confirm incidents/alerts fire correctly.
- Confirm Ollama service reachability in production for AI advice.
- Proxy credentials/auth stored in app settings; never persist credentials in memory.