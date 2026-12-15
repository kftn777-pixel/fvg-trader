# Project memory

## Product intent & audience

- Crypto/forex autotrading web app placing orders on exchanges (primary: Bybit) via a trading bot; MT5 advisor exists as an alternative executor.
- Single owner/operator managing live trading from an admin-style dashboard (Autotrade and Settings pages; Bybit panel with proxy settings and "Check connection").
- 24/7 AI watchdog (background worker) monitors system health, applies safe auto-fixes, sends Telegram alerts, and periodically requests AI profit-tuning advice.

## Brand personality & voice

- Functional, technical troubleshooting tone; UI copy includes Russian-language labels (e.g. "ИИ-наблюдатель 24/7"), suggesting a Russian-speaking end user.

## Visual design & UX direction

- Utilitarian admin dashboard; Watchdog panel deliberately mirrored in two places: Autotrade page (under Margin Call guard) and Settings page (among engine/feed panels) — identical component, same data.
- Watchdog panel: live connection status/balance, on/off switches for monitoring and AI advice, "Ask for advice now" button, latest AI advice display.
- Bybit panel uses proxy credentials format `http://user:pass@host:port`; connection-check reports wallet balance on success.
- New "ИИ (ChatGPT)" panel on Settings page: key input (sk-…), "Сохранить" button, masked hint after save (e.g. `sk-proj…Ab3x`), and "Проверить" test button with confirmation toast.
- Codebase patterns: Panel primitive on Autotrade page render area; backend alert/assistant loop in `server.py`; core modules access `db` collections.

## Decisions, constraints & rationale

- All Bybit API traffic routed through HTTP proxy (Bybit blocks hosting server's country); proxy configured in app settings, not hardcoded. Prior proxy died, causing an order outage; fix path: working proxy (VPS in Germany/NL viable) + sign Bybit agreement (error 110126), verified via "Check connection".
- MT5 executor path requires a connected MT5 terminal with Algo Trading enabled.
- Watchdog design:
  - Checks every minute: executor connection, rejected/skipped-order spike (last hour), no signals in 24h while trading on, executor last-order error.
  - Safe auto-fixes only (cleanup of hanging/stale orders); never trades or touches live positions autonomously.
  - Telegram alerts once per incident plus recovery messages; reuses existing Telegram connection.
  - AI advice every 6 hours: read-only, secrets-free snapshot to the AI advisor; returns 3–5 tuning recommendations, sent to Telegram and stored in app.
  - Starts 3 minutes after boot; if AI provider unreachable, monitoring/alerting continue and advice is retried next cycle.
- AI advisor: ChatGPT when a key is available, otherwise local model fallback. Key can now be entered in-app (Settings → "ИИ (ChatGPT)"); stored as backend secret, masked in responses, never returned to browser. An in-app key takes priority over the `OPENAI_API_KEY` environment variable, which remains a fallback. The strategy tester's AI (build/review) uses the same key.
- Key visibility pattern follows the existing OANDA token handling (store on backend, expose masked status, test endpoint).
- ChatGPT default model fixed to `gpt-4o-mini`; `OPENAI_MODEL` backend setting overrides it.
- `watchdog.py` wired into `server.py` startup and API routes; `_state_doc` made properly async.
- Deployment: production at `https://frontend-production-79d60db3.up.railway.app/` (Railway); recent amendments (Settings-page watchdog, model default, in-app ChatGPT key) require backend + frontend redeploy to go live.

## Open questions & assumptions

- Assumed Bybit executor is active; MT5 advisor role/config unverified.
- Unresolved: whether user replaced the proxy and signed the Bybit agreement; whether orders flow afterward.
- Whether testnet executor shares the same proxy dependency — confirm after proxy replacement.
- Watchdog unverified in live conditions (no DB in sandbox); confirm incidents/alerts fire correctly post-deploy.
- Verify after redeploy: Watchdog panel renders on Settings page; user enters ChatGPT key in-app and "Проверить" succeeds (previously env-var-only path may have had no key set in production).