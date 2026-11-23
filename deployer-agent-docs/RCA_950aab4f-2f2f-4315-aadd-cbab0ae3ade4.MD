# RCA — Bybit connection failure (quantumtrade.app / fvg-signal-desk)

**Mode:** Read-only diagnosis. No redeploy, no secret changes, no DB writes performed.
**Active run:** 950aab4f-2f2f-4315-aadd-cbab0ae3ade4 (success, live). Frontend=cloudflare, cluster=target-3, tier_1.

## Problem statement
Bybit connection (main executor + new testnet executor) fails. User's HTTP proxy `81.199.113.232:3696` (stored in app MongoDB settings → Bybit → field "proxy", format `http://user:pass@81.199.113.232:3696`) refuses TCP on all ports from preview (IP 34.170.12.145), while other outbound on 3696 works. Question: is the proxy dead for everyone, or does it block only the preview IP?

## Evidence

### (1) TCP connectivity from the production cluster
Tested from an ephemeral sandbox on **target-3 — the same cluster as the production pod** — egress IP **34.41.192.254** (a DIFFERENT IP than the preview 34.170.12.145):

```
FAIL 80   0.115s ConnectionRefusedError(111, 'Connection refused')
FAIL 443  0.110s ConnectionRefusedError(111, 'Connection refused')
FAIL 3696 0.110s ConnectionRefusedError(111, 'Connection refused')
FAIL 8080 0.111s ConnectionRefusedError(111, 'Connection refused')
```

Sanity: same pod resolves `api.bybit.com` → 54.192.55.36 and reaches `https://api.ipify.org` (egress IP 34.41.192.254) fine. So general outbound works; **only the proxy host 81.199.113.232 refuses** — immediate RST (~0.11s) on every port.

**Interpretation:** Two distinct source IPs — preview 34.170.12.145 and production-cluster 34.41.192.254 — both get an immediate `Connection refused` (TCP RST) on all ports. An IP-allowlist block typically drops/times out and would affect only the blocked IP; here a second, unrelated IP is refused identically and instantly. That means **nothing is listening on the proxy host / the proxy is down — it is dead for everyone, not a preview-IP-specific block.**

Caveat: the sandbox egress IP (34.41.192.254) is the target-3 cluster egress, representative of (and same cluster as) the production pod, but may not be byte-identical to the production pod's NAT IP. The conclusion does not depend on it — the proxy refuses two different source IPs.

### (2) MongoDB `ea_state` document `_id:"bybit"` (proxy credential NOT printed)
```
_id: "bybit"
at_try: 2026-10-25T19:17:19.029283+00:00
currency: "USDT"
error: ""            (currently empty)
last_error: { at: 2026-10-25T17:51:02.358338+00:00,
              symbol: "EURUSD",
              text: "You must sign the required agreement before trading this contract. (Bybit 110126)" }
```
- No `at` (last-success) field is present on the doc; the only recent activity marker is `at_try` = 2026-10-25, matching the user's "last successful call 2026-10-25".
- `last_error` is a **Bybit account-level agreement error (110126)** from 2026-10-25 — an API-level/account issue, unrelated to the current proxy ConnectionRefused.
- Only the global `ea_state` collection exists. There is **no** `tfd78c21ea4db_ea_state` tenant-prefixed variant (tenant slug is `tfd78c21ea4db`; it has prefixed `settings`, `trades`, etc., but not `ea_state`).

### (3) Backend logs
Last 24h (and 4h) of backend logs show only `/health` and `/api/server/stats` 200 OK — backend is healthy. No lines matching `прокси` / `ConnectError` / `bybit` / `proxy` / `ConnectionRefused` in the window (Loki). The Bybit executor is not emitting connection errors in the visible window — consistent with it being dormant/stuck since the last attempt (`at_try` 2026-10-25), though log retention may not cover the original failures.

## Root cause
The HTTP proxy at `81.199.113.232:3696` is **down / no longer accepting connections for anyone** — it returns an immediate TCP `Connection refused` on all ports from both the preview IP (34.170.12.145) and the production cluster egress IP (34.41.192.254). This is NOT a block of only the preview IP, and it is NOT a platform/app problem — the production backend is healthy and general outbound networking works. Because the Bybit executor routes through this dead proxy, every Bybit call (main + testnet) fails.

Secondary/unrelated: the stored `last_error` (Bybit 110126 "must sign the required agreement") is an account-side agreement requirement from 2026-10-25 that will also need handling once connectivity is restored, but it is not the current connectivity failure.

## Suggested fixes (not applied)
1. **User — third-party proxy:** The proxy `81.199.113.232:3696` is dead/expired. Obtain a working proxy (renew with the proxy provider or provision a new one).
2. **User — update MongoDB settings:** Replace the `proxy` value in the Bybit settings document (DB Manager) with the new working proxy endpoint. Do not rely on the preview value — it points at the same dead host.
3. **User — Bybit account:** Separately, sign the required Bybit contract agreement to clear the 110126 account error before trading resumes.

Nothing to redeploy; no secret in the Secrets tab is implicated (the proxy lives in app MongoDB, not platform secrets).
