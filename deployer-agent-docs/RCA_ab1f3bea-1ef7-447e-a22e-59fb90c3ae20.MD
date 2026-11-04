# RCA — FVG Trader: trades open in MT5 but missing from Journal (e.g. XAUUSD)

Mode: READ-ONLY production MongoDB inspection. No data modified, no redeploy.
DB read: `fvg-signal-desk-test_database` (active run `ab1f3bea-1ef7-447e-a22e-59fb90c3ae20`).
Reference "now" ≈ `2026-11-04T12:50Z` (ea_state.at). `created_at`/`setup_time` are ISO-8601 strings (lexically sortable).

## Tenant scope
`list_collections` shows only TWO tenants:
- Admin (un-prefixed): `ea_orders`, `trades`, `breakouts`, `ea_state`, ...
- `tfd78c21ea4db_` tenant: has `tfd78c21ea4db_trades`, `tfd78c21ea4db_breakouts`, etc. — **but NO `tfd78c21ea4db_ea_orders`.**

→ Only the admin tenant has an `ea_orders` collection, so only the admin tenant has filled/closed EA orders. All findings below are the admin tenant. (The example prefix `ta4d9300a2f71_` in the request does not exist here.)

## ROOT CAUSE (confirmed)
Breakout-strategy MT5 orders (`ea_orders.source = 'bo'`) reference the **`breakouts`** collection (`ref = breakouts.id`), not `trades`. The Journal endpoint `GET /api/trades?limit=500&money=true` reads **only `db.trades`** (no union with `breakouts`/bo orders). Breakout fills are never written into `trades`, so they can NEVER appear in the Journal.

The user's XAUUSD order is exactly this case:
- `ea_orders` doc `id=5e18eda6-273a-42ec-aa56-f7caa0ef12dd`, `source='bo'`, `status='filled'`, `app_symbol/symbol=XAUUSD`, `created_at=2026-11-02T21:31:22Z`, `ref="XAUUSD|down|1793365200"` (a composite breakout key, NOT a UUID).
- `breakouts` has a doc `_id/id="XAUUSD|down|1793365200"`, `status=confirmed`, `trade.status="open"`, direction long, entry 3957.87 → the position DID open in MT5.
- No `trades` doc exists for that ref. So the Journal (trades-only) omits it. Confirmed cause.

By contrast, every `main`-source filled/closed order in the last 30d DOES have a matching `trades` doc (7 of 7, see below), all with recent setup_times — so no `main` order is missing from the Journal.

## Requested findings (raw)

### 1) ea_orders with status in [placed, filled, closed], last 30 days (created_at ≥ 2026-10-05) — 8 docs
(Note: status value `placed` does NOT occur in the data; distinct statuses are cancelled/closed/filled/rejected/skipped/synced.)

| created_at | source | app_symbol | symbol | status | ref |
|---|---|---|---|---|---|
| 2026-11-04T02:00:52Z | main | USDCHF | USDCHF | closed | 1d737c6e-75c3-46a0-b709-ef24dd970eb6 |
| 2026-11-03T10:00:48Z | main | GBPAUD | GBPAUD | closed | 4d6e5681-1e5a-4cea-a4d5-a51f0fc2b46f |
| 2026-11-02T21:31:22Z | **bo** | **XAUUSD** | **XAUUSD** | **filled** | **XAUUSD\|down\|1793365200** |
| 2026-11-02T18:16:27Z | main | PLTR | PLTR | closed | 10bb3390-cdac-4756-94bb-1ad0b506a81f |
| 2026-11-02T02:16:36Z | main | EURCHF | EURCHF | closed | 3469abaa-49a6-457e-9a1e-6d57f8d496c2 |
| 2026-10-27T17:01:12Z | main | GBPAUD | GBPAUD | closed | 887fb91a-f3d5-4459-b877-1752400eb8c2 |
| 2026-10-26T15:03:13Z | main | EURUSD | EURUSD | closed | cadc8b06-7352-4122-98a9-126bd92ccf06 |
| 2026-10-26T01:01:09Z | main | GBPAUD | GBPAUD | closed | f4f5f4de-bbbe-429c-b647-a70a254dcf1d |

### 2) ref resolution
**source='main' (7) — all present in `trades`:**
| ref (=trades.id) | trades.status | trades.source | setup_time |
|---|---|---|---|
| 1d737c6e-... (USDCHF) | open | live | 2026-11-03T22:00:00Z |
| 4d6e5681-... (GBPAUD) | open | live | 2026-11-03T06:00:00Z |
| 10bb3390-... (PLTR) | closed | live | 2026-11-02T14:00:00Z |
| 3469abaa-... (EURCHF) | closed | live | 2026-11-01T22:00:00Z |
| 887fb91a-... (GBPAUD) | closed | live | 2026-10-27T13:00:00Z |
| cadc8b06-... (EURUSD) | open | demo | 2026-10-26T12:00:06Z |
| f4f5f4de-... (GBPAUD) | closed | live | 2026-10-25T21:00:00Z |

All 7 setup_times are newer than the Journal's 500-row cutoff (2026-09-29, see #4), so all 7 ARE in the default Journal view.

**source='bo' (1):** ref `XAUUSD|down|1793365200` → EXISTS in `breakouts` (status confirmed, trade.status open). Not in `trades`. → missing from Journal.

### 3) ea_orders grouped by (source, status) — all-time (total 175)
- main: closed **7**, filled 0, rejected 50, cancelled 13, skipped 48, synced 13 → 131
- bo: closed 0, filled **1**, rejected 3, cancelled 0, skipped 0, synced 2 → 6
- test: 38 (status breakdown not enumerated)

### 4) Journal 500-row cutoff & trades by source
- trades total = **7560**; by source: **backtest 7341, live 218, demo 1**.
- 448 trades have setup_time ≥ 2026-10-07T18:00:00Z; continuing the desc order, the **500th-newest trade's setup_time = `2026-09-29T06:00:00+00:00`** (a backtest row). Any trade with an older setup_time falls outside the default `limit=500` Journal page.

### 5) ea_state {_id:'ea'}
`ver=5`, `at=2026-11-04T12:50:21.904Z`, `account="10013399156"`, `balance=97903.46`. (token not read.)

## Secondary / latent issue
`trades` is 97% backtest (7341 / 7560). The Journal sorts `trades` by setup_time desc with no source filter (per the reported behavior) and caps at 500, so backtest rows dilute the window. Today the cutoff is 2026-09-29, so recent live trades still show; but as backtests with recent setup_times accumulate they will push older live trades out of the default 500-row view.

## Fix ownership
Code (E1). This is an application query/ingestion gap, not a secret/infra/tier/DB-data problem. No data edit required. Not reproduced in a sandbox because it depends on the live production dataset (read-only diagnosis only).

Options:
1. Make the Journal include breakout-sourced orders — union `breakouts` (or `ea_orders` where source='bo') into the Journal response, OR write bo/breakout fills into `trades` at ingestion so they surface like `main` trades.
2. Separately, consider excluding `source='backtest'` from the live Journal (or paginate / raise the limit) so real trades are not crowded out of the default 500-row page.
