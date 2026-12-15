# Project memory

## Product intent & audience

- Crypto/forex autotrading web app that places orders on exchanges (primary: Bybit) via a trading bot; also supports an MT5 advisor as an alternative executor.
- Owner/operator audience: single user managing live trading from an admin-style dashboard (Autotrade page with a Bybit panel including proxy settings and "Check connection").

## Brand personality & voice

- Functional, technical troubleshooting tone; UI copy includes Russian-language error messages (e.g., proxy connection failure text), suggesting a Russian-speaking end user.

## Visual design & UX direction

- Standard admin dashboard layout; Bybit configuration panel on the Autotrade page with fields for proxy credentials (`http://user:pass@host:port`) and a connection-check button that reports wallet balance on success.
- No distinct visual identity established yet; treat UI as utilitarian.

## Decisions, constraints & rationale

- All Bybit API traffic (orders, wallet checks, testnet executor) is routed through an HTTP proxy because Bybit blocks the hosting server's country; proxy is configured in app settings, not hardcoded.
- Production frontend deployed at `https://frontend-production-79d60db3.up.railway.app/` (Railway); frontend and backend both respond/healthy.
- Diagnosed outage (orders not placing): the configured proxy at `81.199113.232:3696` refuses all connections from all locations — dead/expired lease — so no Bybit calls go out. App has a dedicated error message for this case.
- Separate account-side blocker: Bybit error 110126 — required agreement must be signed on Bybit before trading the flagged contract; persists even after proxy is fixed.
- Recommended fix path (no code changes): obtain working proxy (VPS in Germany/NL viable), update proxy in Bybit panel, sign Bybit agreement, verify via "Check connection".
- MT5 executor path requires a connected MT5 terminal with Algo Trading enabled; evidence pointed to Bybit proxy as the actual culprit.

## Open questions & assumptions

- Assumed Bybit executor is the active one; MT5 advisor role/config unverified.
- Proxy credentials/auth scheme stored in app settings; avoid persisting any credentials in memory.
- Unresolved: whether user has replaced the proxy and signed the Bybit agreement; whether orders flow afterward.
- Whether testnet executor shares the same proxy dependency (code suggests yes) — confirm after proxy replacement.