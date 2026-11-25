# FVG Trader v1.1 — PRD

## Original problem
Pine v5 strategy in TradingView finds setups (S1 correction W→H4, S2/S3 trend, R-C/R-A range) on all chosen pairs and sends events to a backend. Backend keeps journal & stats per pair × strategy, renders its own charts (W FVG yellow, D FVG orange, H4 FVG blue, fractals purple, dark) with nearest weekly fractals, sends to Telegram with entry explanation. Risk limit per currency, idempotency, webhook secret, TV IP allowlist, emergency pause, limit cancel after 6 H4 bars, gap-skip, OANDA fallback (text first, charts later). Stats heatmap, slices, equity curves, fractal-vs-fixed target, CSV import, bot-vs-me.

## User choices
28 OANDA FX + XAUUSD · Telegram bot token given (chat_id pending) · OANDA creds pending · no auth · TV plan unknown.

## Architecture
FastAPI (server.py, trades.py, stats.py, analysis.py, candles.py, charts.py, telegram_client.py, pine/fvg_trader.pine) + MongoDB (trades, events [unique key], settings, candle_cache) · React (CRA JS) + Tailwind + shadcn + lightweight-charts + recharts.

## Implemented (2026-06)
- Webhook /api/webhook/tradingview: secret, IP allowlist, idempotency, pause, phase check, per-currency risk → skipped_risk
- Lifecycle setup/fill/breakeven/tp/sl/cancel/gap_skip, R calc, auto-cancel of stale limits, charts retry queue
- Telegram text (HTML + ✓/✗ checklist) then album H4(120)/W1(60) via mplfinance; replies for follow-up events
- Market analysis: Williams fractals p=2 confirmed, FVG with partial mitigation, nearest unswept W fractals (52w), phase
- OANDA v20 candles with Mongo cache + stale fallback; synthetic DEMO candles when no token (MOCKED)
- Stats: heatmap matrix, slices, equity portfolio/pair, target compare, bot-vs-me, <30 sample flag
- CSV import (Strategy Tester list of trades), demo signal/history generator
- UI pages: Terminal, Journal+drawer, Statistics, Import CSV, Pine Script, Settings
- Pine v5 script (S1,S2,S3,R-C,R-A, BE, cancels, gap-skip, alert JSON) — not compiled in TV yet

## Iteration 2 (2026-06)
- Daily Telegram report (cron Mon–Fri 21:00 MSK), Telegram inline buttons Взял/Пропустил (webhook /api/telegram/update)
- Deploy blocked: insufficient ECU credits

## Iteration 3 (2026-06)
- CB official rate line (#2563eb 3px): BoC (CAD), BoE (EURGBP), RBA (EURAUD/GBPAUD), else ECB fixing cross; none for XAU
- Commercial bank avg buy/sell (thick dashed) + mid (thin) #22d3ee: JPY → MUFG+SMBC, AUD → Westpac; hourly cron snapshots
- No open bank sources found for USD, GBP, CHF, CAD, NZD quotes

## Iteration 4 (2026-06)
- Interactive charts: timeframe switch W1/D1/H4 (/api/chart-data tf=D added) + H4 FVG on/off toggle (persisted)

## Iteration 5 (2026-06)
- Candles from TradingView public chart websocket (tvfeed.py), default source; settings candle_source tradingview|oanda|demo, tv_exchange prefix
- Telegram chat_id configured by user (1339563278)

## Iteration 6-8 (2026-06)
- Last W high/low fractal lines, nearest unswept W low beyond 52w; TradingView-style trades on chart (bg #dbdbdb), position boxes with labels, right-click menu, drag SL/TP (PATCH /levels)
## Iteration 9 (2026-06)
- Trading moved to backend: engine.py (S1/S2/S3/R-C/R-A + lifecycle) on closed TradingView H4 candles; cron engine-scan every 15 min; settings.signal_source backend|pine (webhook 409 in backend mode); engine params in Settings; live forming bar on charts (/api/live-bar)

## Iteration 10 (2026-06)
- Engine walk-forward backtest (/api/backtest/run, results source backtest origin engine_bt) + Statistics panel
- Manual positions drawn on chart (+Long/+Short) → /api/trades/manual (strategy MAN), managed by engine, counted on 'Я' side of bot-vs-me

## Backlog
- P0: user to set Telegram chat_id (Settings → «Найти чат») and OANDA demo token/account
- P1: verify Pine compiles in TradingView & tune; real spread from OANDA pricing
- P1: forward-test 2–3 months; backtest import per pair
- P2: re-entry tracking for range on backend, alerts quota helper

## Iteration 14 (2026-06) — Self-analysis & self-improvement
- selfanalysis.py: per closed trade MAE/MFE, post-exit move, counterfactual R (fact / fixed 2R / fixed 3R / nearest W fractal / no-BE), diagnostic tag (stop_hunt, be_cut, be_saved, near_miss, early_tp, instant_loss, plain_loss, clean_win); stored in trade.analysis; leaks/edges by strategy/pair/pair×strategy/phase/direction/H4 hour/weekday/target type/failed checklist item (n≥15); rule-based recommendations; process pool (no event-loop blocking)
- selfimprove.py: walk-forward optimizer (70% train / 30% OOS) over min_fvg_atr, sl_buf_atr, be_at_r, dev_atr, arm_bars + pair×strategy blocking (engine param `blocked`); package proposed only if OOS total R & expectancy improve (≥30 trades); apply manually; rollback any applied/superseded package to its params_before (later packages marked rolled_back); re-apply; older proposals → expired
- Endpoints: /api/self/status|history|analyze|optimize|weekly-now|packages|packages/{id}/{apply|rollback|reject}; crons self-analysis (every 6h) + self-improve (Sun 12:00 MSK, Telegram report) — 5/5 cron slots used
- UI: page «Самоанализ» (/self), self-analysis block in trade drawer; EnginePanel save preserves `blocked`
- Tested: iteration_14 100%

## Backlog
- P2: forward-test 2–3 months, monitor packages
- P2: Telegram inline button «Применить пакет»

## Iteration 15 (2026-06) — Breakeven trades separated
- stats.metrics: BE = |R| ≤ 0.05 counted separately (`be`, `wins`, `losses`); winrate = wins/(wins+losses); expectancy/total over all trades
- UI: Statistics/Self-analysis winrate «(без БУ)» with W/L/БУ sub, БУ column in slices/leaks, heatmap tooltip; daily Telegram report shows плюс/минус/БУ

## Iteration 16 (2026-06) — Weekly fractal breakout scanner
- breakout.py: on each closed H4 bar (hooked into engine-scan cron, every 15 min, gated to new bars) scans 48 TradingView instruments (29 FX/XAU + 19 OANDA commodities/indices) + any user-added TV ticker; signal when H4 wick pierces an unswept W fractal (Williams p2)
- Telegram photo: H4 chart with W/D FVG, broken fractal, other live W fractals, target; caption with phase + theoretical direction (trend/correction same bias → continuation; else false break → return); target = nearest unswept W fractal or W/D FVG
- Follow-up: second photo on first confirmed H4 FVG after the break (≤30 bars, else expired); first scan silently backfills last ~2 weeks
- API: /api/breakouts, /breakouts/config (GET/PUT), /breakouts/check, /breakouts/scan, /breakouts/status, /breakouts/{id}/chart.png?stage=break|fvg; UI page «Пробои» (/breakouts)
- Existing strategy signals/reports unchanged. Tested: iteration_15 100%

## Iteration 17 (2026-06) — Breakout stats + trades after first H4 FVG
- After first confirmed H4 FVG: virtual trade (market at close of confirming bar, SL beyond nearest unswept H4 fractal p2, TP = nearest D/W FVG in FVG direction); tracked TP/SL/timeout(180 bars); Telegram FVG photo with entry/SL/TP + buttons «Вошёл/Пропустил» (callback b:*), TP/SL replies
- Scenario check: 1R (=ATR H4) toward scenario before 1R against (120 bars)
- /api/breakouts/stats (all|history|live) per instrument & by kind; /api/breakouts/rebuild (history ~1500 H4 bars, backfill events only); separate from main stats & risk limits
- Charts (breakout + strategy H4): nearest D and W FVG above/below always kept in frame; breakout charts centred on event time with D/W as of then; unified lookback W=400/D=1000
- Tested: iteration_16 (24/24 backend, UI 100%)
- Note: nearest-FVG TP often gives tiny R:R (history: TP-before-SL 55.9% but −23R, PF 0.86)

## Iteration 18 (2026-06) — Breakout min R:R, instrument history flag, equity
- build_trade: TP = nearest D/W FVG at ≥1.5R (MIN_RR); closer zones skipped; history rebuilt (346 trades, −6.9R, PF 0.97; continuation +12R, false break −18.9R)
- history_note(): break & FVG Telegram captions show instrument breakout history; ⚠ ПЛОХАЯ ИСТОРИЯ when ≥10 closed trades & expectancy < 0, «мало данных» if <10; per-instrument quality badge in stats table
- Equity curve (all signals vs «Вошёл» trades) on /breakouts (stats.equity, equity_entered)
- Self-tested (curl + screenshots)

## Iteration 19 (2026-06) — H4 FVG strictly after break
- first_fvg: any H4 FVG (no size filter) whose first candle is the break bar or later; breakout screenshots draw only D and W FVG (no H4 box); strategy charts unchanged
- History rebuilt: 360 trades, +39.1R, PF 1.17 (continuation +15.3R, false break +23.8R)

## Iteration 20 (2026-06) — Mute bad instruments, 3000-bar history, weekly breakout summary
- config.muted: instruments still tracked in stats but no Telegram; POST /api/breakouts/mute-bad?source=, per-row bell toggle, «Включить все»
- History rebuilt on 3000 H4 bars (since 12.2023): 1055 breakouts, 754 trades, +10.4R PF 1.02; 23 bad / 22 good / 3 few
- Weekly summary (GET preview / POST send /api/breakouts/weekly) sent in the Sunday 12:00 MSK cron (self-improve) — no free cron slots; UI button with confirm preview
- Tested: iteration_17 (19/19 backend, UI 100%)

## Iteration 21 (2026-06) — Muted excluded everywhere + breakout self-analysis
- Muted instruments and config.filters (kinds, agree_only, min_rr, phases_off) apply to stats totals/equity/table and Telegram; muted rows shown greyed in per-instrument table
- bo_analysis.py: leaks/edges by slice (type, phase, side, FVG vs scenario, R:R, stop type, weekday, instrument), recommendations with in-sample + last-30% check, greedy filter packages (train 70% / test 30%), apply/rollback/reject (/api/breakouts/analysis, /analysis/propose, /packages); weekly cron proposes and mentions in weekly summary
- PackagesPanel generalized (base prop). Tested: iteration_18 (9/9, UI 100%)

## Iteration 22 (2026-06) — Breakout trade viewer + per-trade self-analysis
- /api/breakouts/list (filters symbol/result/kind/include_muted, pagination) and /api/breakouts/item/{id} (excluded reasons, tag, what-if labels)
- trade_analysis per closed trade: MAE/MFE, post-exit move, tag (clean_win/early_tp/stop_hunt/near_miss/instant_loss/plain_loss/timeout), what-if (wide SL ×1.5, TP 2R/3R, next D/W FVG); history rebuilt
- Analysis adds tag breakdown, what-if table (all / last 30%) and what-if recommendations; consistent 30% baseline
- UI: «Пробои и сделки» table with filters & pages; side card (chart with entry/exit markers, break/trade/self-analysis blocks, ← →). Old events table removed
- Tested: iteration_19 (backend 16/17 → MAE/MFE clamp fixed, UI 100%)

## Iteration 23 (2026-06) — Break/entry points + entry rationale
- Breakout charts: bold «ПРОБОЙ» diamond and «ВХОД LONG/SHORT» triangle markers; window starts ≥20 bars before the break (up to 200 bars)
- bo_analysis.entry_note: why this direction (direction = first post-break H4 FVG: bull→long, bear→short — verified 769/769), break vs entry (continuation/return), pros/cons (scenario, phase bias, R:R≥2, range), similar-setup history, verdict сильный/средний/слабый; in card (bo-card-entry-note) and as Telegram reply to FVG photo
- Self-tested (curl + screenshots)

## Iteration 24 (2026-06) — First post-break H4 FVG ≥ 0.3 ATR
- first_fvg: gap ≥ FVG_MIN_ATR (0.3) × ATR(14) of H4 at the confirming bar; D/W zones and strategy engine unchanged; history rebuilt
- Result (no filters): 727 trades, −50.7R, PF 0.90; with user's current filters/muted: 185 trades, +77.7R, PF 1.78

## Iteration 25 (2026-06) — Min 1:2 + MT5 EA download
- MIN_RR = 2.0 (TP = nearest D/W FVG at ≥2R); DEFAULT_FILTERS.min_rr 2.0, candidates 2.5/3/4; history rebuilt (all 707 trades −27R PF 0.95; with user's 36 muted: 178 trades +89.6R PF 1.9)
- backend/mql5/FVG_WFractal_Breakout.mq5 template; GET /api/breakouts/mt5 fills current settings/filters (min RR, FVG ATR, kinds, agree, phases) → attachment; UI button «Код для MT5»
- EA not compiled in MetaEditor here (no MT5 in container) — user to compile & report errors

## Iteration 26 (2026-06) — MT5 report compare, threshold compare, fullscreen chart
- mt5report.py: parse MT5 tester HTML (UTF-16/UTF-8, EN/RU), pair in/out deals, SL from orders → R; compare with app trades (symbol+side+entry ±10h, broker offset shown); /api/mt5/reports CRUD + /compare; UI panel «Отчёт тестера MT5»
- compare_thresholds (0/0.1/0.2/0.3/0.5 ATR) in process pool → /api/breakouts/thresholds(+/run); config.fvg_min_atr (used by scanner, rebuild, EA); UI apply → rebuild. Result: 0.3 best on last 30% (+58R)
- dedupe(): two breakouts leading to the same trade counted once (stats, analysis, MT5 compare, Telegram)
- Fullscreen breakout chart (HD 220dpi, fit / 1:1 zoom, Esc) from trade card
- Tested: iteration_20 (13/13 backend, UI pass); fixes from its report applied

## Iteration 27 (2026-06) — Fullscreen: MT5 overlay, ← → navigation, PNG download
- Chart ?mt5=<report_id> overlays matched MT5 trade (orange entry/exit markers, SL/TP dashed; times shifted by median broker offset); GET /api/breakouts/item/{id}/mt5?rid=
- Fullscreen viewer: ← → buttons + arrow keys across trades, MT5 report select (reports mapped to the same instrument), PNG download (?download=true → attachment)
- Self-tested (screenshot + curl)

## 2026-06 — Readable breakout trade charts
- render_breakout rewritten: window = break−15 … exit+10 H4 bars (auto-merge to H8/H12/D if >200 bars), y-scale only candles + trade levels.
- Marks: ПРОБОЙ (diamond+vline+date/price), ВХОД (arrow+vline), ВЫХОД (X, TP/SL/ТАЙМАУТ/ОТКРЫТА, date, R; floating R for open), dotted entry→exit, TP/SL position zones, info box, MT5 overlay kept.
- Chart route loads enough H4 history for old trades (was 300 bars → wrong period shown). First load of an old trade per symbol may take ~30-60s (TradingView fetch), then cached.

## 2026-06 — Trade review in Statistics + Breakout ENTRY self-analysis
- Statistics: TradeExplorer (list under slices, filters pair/strategy/result, heatmap row/cell sync, pagination) → TradeCard (render_trade chart: signal/entry/exit, TP/SL zones, W/D FVG; entry note pros/cons/similar trades; MAE/MFE/tag/what-if; fullscreen FullImage with ←/→, PNG download). API: GET /api/stats/trades, /api/trades/{id}/review, /api/trades/{id}/review.png.
- Breakouts: entry params (breakout.DEFAULT_ENTRY: entry_mode market|near|mid|far (limit with retest, status pending/no_fill), fvg_min_atr, fvg_index 1|2, sl_buffer_atr, max_wait). bo_entry.py: what-if replay of all events, one-at-a-time table + coordinate ascent on 70% train, check on last 30%; entry packages (bo_packages kind=entry) apply/rollback + optional auto-apply (cfg.entry_auto); weekly cron. Applying entry params recomputes backfill history (bo_entry.reapply).
- Config timeline: bo_config_history snapshots on every save_config change; POST /api/breakouts/restore?date= restores state as of end of that day; journal in bo_rollbacks. UI: EntryAnalysis.jsx, ConfigTimeline.jsx (shadcn Calendar, ru).
- Note: MQL5 EA export still implements market entry only.
- Cleaned 40 synthetic test "live" trades (no origin) left by earlier test runs.

## 2026-06 — Rule "first H4 FVG beyond broken W level" (toggle)
- Filter `beyond_only` (bo_analysis.beyond/passes): break of W low → only bearish FVG with top < level (short); break of W high → only bullish FVG with bottom > level (long); otherwise no trade. Affects Telegram, stats, self-analysis (also a candidate in filter optimizer), item exclusion reasons, entry note, chart info box, MT5 EA (InpBeyondOnly).
- UI: BeyondRule.jsx panel (switch + kept/dropped stats + last-30% check). API: PUT /api/breakouts/config {beyond_only}, GET /api/breakouts/beyond-rule. Default OFF.

## 2026-06 — Per-pair rules & two-FVG rules (bo_rules.py)
- Beyond rule now per pair: filters.beyond_pairs (None=all, []=none). Pair recommended if with-rule R > without and ≥5 trades; walk-forward check (pairs picked on 70%, measured on 30%). Manual edit via checkboxes; weekly refresh for enabled rules. MT5: InpBeyondPairs.
- Two-FVG rules: after 1st-FVG trade opens, 2nd H4 FVG (≥ATR threshold, ≤30 bars, before exit) → rule actions switch (close at 2nd FVG confirm close + new trade by 2nd FVG) or exit. Catalog: rev_1.5/2/3 (opposite & ≥k×) + 24 combos (same/opp × size/beyond/agree × action). Per-rule switch + pairs (cfg.rules[rid] = {on, pairs, score}); priority by score. Effective trade stored in ev.trade (status may be rule_exit; rule.trade2), original in ev.base. Telegram "rule" message. Charts draw trade 1 + trade 2 and both FVGs; info box moved below the chart.
- API: GET /api/breakouts/rules, POST /api/breakouts/rules/run, PUT /api/breakouts/rules/{rid|beyond} {on,pairs}. Changes trigger boe.reapply (with dirty-rerun).
- First analysis (267 trades, 222 with a 2nd FVG): no two-FVG rule confirmed on last 30% with ≥3 cases; reversal ≥3× best but tiny sample. Beyond per-pair: 6 pairs +21.9R on full history, walk-forward −0.6R. All rules OFF by default.
- Two-FVG rules NOT in MT5 EA.

## 2026-06 — Prune losing pairs/strategies (Statistics, engine strategies)
- prune.py + API: GET /api/prune/state, GET /api/prune/preview?source=all|live|backtest, POST /api/prune/apply?kind=pairs|strategies&source=, POST /api/prune/enable {kind: pair|strategy|combo, item|null}.
- Losing = ≥10 closed trades & total R < 0 for the selected source. Pairs → settings.disabled_pairs (engine skips new setups, still manages open trades). Strategies: total<0 → engine.enabled[st]=False; for others pair+strategy combos <0 → engine.blocked (tracked in settings.pruned_blocked so "включить всё" doesn't remove self-improvement blocks). History in prune_log.
- selfimprove.apply now merges existing blocked with package blocked.
- UI: components/stats/PrunePanel.jsx (preview dialog with effect in R, re-enable chips, history).

## 2026-06 — Stop-loss widening optimiser
- Engine: P.stop[strategy] = {buf (×ATR added), mult (×distance), tp: same|rr} applied in engine.evaluate setup(). stopopt.py: 17 variants (base, +0.1/0.25/0.5/0.75/1.0 ATR, ×1.25/1.5/2 × tp same/rr) full backtest sim per variant, per-strategy 70/30 walk-forward; per-strategy packages in stop_packages (apply/rollback/reject). API: GET /api/stopopt, POST /api/stopopt/run, POST /api/stopopt/packages/{id}/{apply|rollback|reject}. UI: components/stats/StopOptPanel.jsx (Statistics).
- Breakouts: DEFAULT_ENTRY gains sl_mult, tp_mode; TP now chosen with the unwidened risk, then stop widened by mult/buffer (tp same price or scaled to keep R:R). bo_entry adds stop grid (stop_table) + candidates in ascent. UI table in EntryAnalysis.
- First run: R-A +0.1 ATR (TP same) proposed (test +34.5R → +85.0R); S1/S3/R-C no improvement; breakouts: every widening worse (base 110R → ≤91R). S2 has 0 trades in the engine simulation (S2 trades in DB come from CSV import).

## 2026-06 — Stop per pair, trailing stop, Telegram result messages
- Engine: P.stop_pair["SYM|ST"] overrides P.stop[ST]; variant dict {buf, mult, tp, trail}. Trailing (engine.walk): after +trail R, SL moves behind last confirmed H4 fractal −/+0.1×avg range, only favourable; events trail_on (persists trade.trail_on) and trail (updates trade.sl, Telegram "Стоп подтянут"). backtest.resolve uses actual SL price on exit.
- stopopt: 20 variants (+3 trailing); per-pair (≥20 trades, train & test better) → package kind stop_pairs (apply writes stop_pair entries of the strategy; rollback restores). UI: pair table + purple packages in StopOptPanel.
- Breakouts: E.trail_at [None,1,1.5,2] in entry analysis (walk_trade trailing; sl_final stored).
- Telegram results: replies to original signal (existing); fallback adds entry info if no original message; tp/sl/BE/timeout/rule results end with "Итог форварда" (all / pair / strategy; breakouts: all breakouts / pair). BE close shown as "🛡 Закрыта в безубыток". Breakout notifications no longer require fvg_message_id (skip backfill only).

## 2026-06 — Data transfer preview → published (Stage 1 MVP)
- datasync.py: bundle (gzip bson-json) = trades source∉{live,demo}, breakouts backfill, collections (improvements, bo_packages, stop_packages, bo_config_history, bo_rollbacks, prune_log, bo_rules_runs, stop_runs, bo_entry_runs, bo_thresholds, backtest_runs, self_analysis), settings keys (engine, breakout, pairs, disabled_pairs, pruned_blocked, risk/limit/candle settings). Not transferred: live/demo trades, Telegram, pause, OANDA, IP allowlist.
- API: GET /api/sync/status (fingerprint, backup_at, log), GET /api/sync/export, POST /api/sync/preview (multipart file; stores pending in sync_blobs chunks), POST /api/sync/apply (backup → replace), POST /api/sync/restore.
- UI: components/DataSyncPanel.jsx in Settings (fingerprint, export, import with now/after compare dialog, restore).
- Backlog: Stage 2 (choose parts, per-pair diff), Stage 3 (direct one-click push with secret, reminder).

## 2026-06 — Rule «Дневной FVG на пути к цели» + deploy fix
- bo_dfvg.py: if D FVG near edge < 1/3 path to TP → wait (≤30 H4) for entry into zone and body close beyond far edge → market entry, SL behind nearest H4 fractal (bo.stop_level), TP unchanged, R:R ≥ 2; body close back beyond near edge / signal SL before touch / timeout → cancel (statuses dfvg_wait/dfvg_cancel/dfvg_low_rr/dfvg_expired).
- Stored as cfg.breakout.rules.dfvg {on,pairs}; analysis in bo_rules.run → last.dfvg (per-pair, train/test split); UI DfvgRule.jsx on Breakouts page; Telegram replies for dfvg entry/cancel.
- Deploy: added GET /health and /api/health; scan_symbol evolve moved to thread.

## 2026-06 — Фото-фильтр (numpy CNN по снимкам H4+W)
- vision_cnn.py: rasterized snapshots (64 H4 bars + 32 W bars, 2×40×64 int8), CNN conv8-conv16-dense32, Adam, early stop, mirror augmentation.
- vision.py: separate models main/bo (db.vision_models), label +1ATR before −1ATR in 30 H4, 70/30 time split, per-pair test report + honest confirm (select on 1st half of test, verify on 2nd), examples PNG; trained in ProcessPool.
- Filter: bo → filters.vision_only/vision_pairs in bo_analysis.passes (events tagged ev.vision); main → settings.vision_main, process_event sets status skipped_vision.
- API: GET /api/vision/state, POST /api/vision/train/{main|bo}, PUT /api/vision/{kind}, GET /api/vision/example/{kind}/{i}. Weekly cron retrains both.
- UI: VisionPanel on /breakouts (bo) and Statistics (main). Current result: no edge (main 51% vs 50%, bo ~55-57% vs baseline). Both filters OFF.
- 2026-06 update: shared market CNN trained on every 4th H4 bar of all instruments (~58k snapshots, 70% time split, mirror-flip aug, 6 epochs, ~7 min, ~630MB peak in subprocess); one button trains both reports. Filter blocks only if confidence >60% AND against trade (tag.block). Telegram: prediction line in signal caption + reply photo of the two snapshots (main setups and breakout FVG). Result: market acc 50.3% = base, 0 confident predictions → filter never triggers.
- 2026-06 v2 vision: snapshots 3×32×64 (H4 candles; W candles over W FVGs; H4 FVG boxes ±1, fractal lines ±2, TP +3 / SL −3), shorts mirrored to long. Pretrain on market (±1 ATR), fine-tune on trades label TP-before-SL (r>0) with class-balanced loss; balanced accuracy reported. Block = p(TP) < 0.4. Forward stats (vision.forward / forward_text) in /api/vision/state, UI and weekly Telegram. Result: balanced acc main 48.1%, bo 50.9% → no edge.

## 2026-06 — CFD-группы Bybit (индексы / акции / товары)
- instruments.py: 12 indices, 20 US stocks, 7 commodities; Bybit names (main engine ids) → TradingView tickers (breakout ids), pip sizes; group().
- Main engine: settings.groups toggles; get_settings derives pairs = base_pairs + enabled groups; first enable runs backtest.run(3000, syms) for that group. currencies() for CFD = [sym]; pip_size from map.
- Breakouts: cfg.groups (default indices+commodities ON, stocks OFF), config() derives symbols; first enable runs bo.rebuild(3000, syms); labels "US500 · S&P 500".
- API: GET /api/instruments, PUT /api/instruments/{main|bo}/{group}; /api/stats?group=…, stats.by_group, breakouts/stats.by_group.
- UI: GroupToggles (Statistics + Breakouts), Statistics group tabs. Backtest: indices +199.6R/1629, stocks +1090.5R/2957, commodities +176.6R/1275 (forex +1438.5R/4839). Main groups currently OFF.
- Fixed selfanalysis._cf missing symbol/strategy (KeyError in walk).

## 2026-06 — ResNet-18 фото-модель (PyTorch CPU)
- vision_render.py: 224×224 RGB screenshot (H4 56 bars top with FVG boxes, unswept fractal lines, TP/SL; W 32 weeks bottom); shorts mirrored.
- vision_resnet.py: ImageNet ResNet-18 (models/resnet18_imagenet.pth, shipped in repo), conv1/layer1 frozen, BCE pos_weight balance, 3 epochs, bs 32; trained on trades only (70/30 time split), weights saved fp16 to backend/models/vision_resnet18.pt (ships with deploy). Progress via /tmp/vision_resnet_progress.json.
- vision.py: settings.vision_arch (cnn|resnet) picks model for filter/Telegram; set_arch retags breakouts; train_resnet; state returns models per arch; example PNG per arch. Endpoints: POST /api/vision/train-resnet, PUT /api/vision/arch. Train endpoints use asyncio.create_task (BackgroundTasks blocked reload/shutdown).
- requirements.txt: torch/torchvision +cpu with --extra-index-url https://download.pytorch.org/whl/cpu. datasync includes vision_models + vision settings.
- Result (test 30%): main ResNet bacc 52.9% (CNN 48.1%), TP-rate kept 17% vs blocked 8.8%, but blocks 83% of trades → −506R total (expectancy/trade 0.25R → 0.37R). Breakouts ResNet 44.1% (worse). Active arch = CNN, filters OFF.
- 2026-06: threshold scan (_scan: block lowest X% P(TP) on test, both halves, R/trade, rec ≤30%), strong = top-20% P(TP) (mark mode). settings.vision_thr[arch][kind]; config mode block|mark (bo: filters.vision_mode). Endpoints PUT /api/vision/thr/{kind}, POST /api/vision/rescore-resnet, PUT /api/vision/{kind} {mode}. Telegram: "💪 Сильный сетап". Result ResNet main: no cut ≤30% improves R; strong top-20%: TP 17.3% vs 8.5%, 0.39R vs 0.23R/trade. Active: arch=resnet, main mode=mark, thr none.
- 2026-06 deploy fix: build ignored --extra-index-url → torch/torchvision pinned as direct wheel URLs (download.pytorch.org/whl/cpu, cp311 manylinux_2_28 x86_64 + aarch64 via platform_machine markers). Don't regenerate requirements.txt with plain pip freeze (it would write torch==…+cpu again) — re-apply the URL lines.
- 2026-06 deploy fix v2: platform regenerates requirements via pip freeze → torch removed from venv/requirements. ResNet inference = onnxruntime (models/vision_resnet18.onnx + .json id). Training torch lives in /root/torchlib (sys.path injected in vision_resnet._torch), preview only; prod train-resnet → 422. NEVER pip install torch into the venv.

## 2026-06 — Автоторговля Bybit MT5 (вкладка /autotrade)
- autotrade.py: settings.autotrade {enabled, full_auto, risk_pct, max_open, daily_loss_pct, halted, sources{main,bo}, suffix, symbol_map, token}; collections ea_orders (oid 10-hex = MT5 comment), ea_commands, ea_state.
- Hooks: main «Взял» (TG d:took / PATCH decision) → on_main; bo «Вошёл» (b:entered) → on_bo; full_auto: main setup notify / bo fvg & dfvg_entry notify → auto(); app cancels (main cancel/gap_skip, bo no_fill) → cmd cancel; bo timeout/rule_exit → cmd close.
- EA protocol (text): GET /api/ea/poll?token&account&balance&equity&open_oids&dd → CFG|risk|max_open|daily_loss|halted, ORDER|oid|sym|dir|type|entry|sl|tp, MANAGE|oid|be_at, CMD|id|oid|cancel/close/closeall. POST /api/ea/report (form) status placed/filled/rejected/cmd_done. Stale 'sent' >90s → rejected.
- MQL5 template backend/mql5/FVG_Bybit_Bridge.mq5 (URL/TOKEN injected by GET /api/autotrade/ea.mq5?url=). Risk-% lot sizing, BE, daily loss stop (GlobalVariable day start balance), closeall.
- Other API: GET /api/autotrade/state, PUT /api/autotrade/config, POST /api/autotrade/halt {on}, /token, /cancel/{oid}, /test {symbol} (BUY LIMIT −3%). autotrade settings NOT in datasync (token per env). Default: disabled.

## 2026-06 (fork)
- Fixed F811 duplicate imports in server.py (Request, PlainTextResponse)
- Autotrade orders table: skipped orders hidden by default, toggle "Показать пропущенные (N)"
- Pending: MT5 vs app trade count clarification (P2), Data Sync phases 2-3 (P2)

## 2026-10 — Проверка EA, сверка MT5, синхронизация в 1 клик, сводка автоторговли
- EA v2 (backend/mql5/FVG_Bybit_Bridge.mq5, download with UTF-8 BOM): poll sends ver=2, mode demo|real|contest, algo, cur, server, company, lev, err, open_pos (positions) and open_ord (pending orders) separately; Report url-encoded; closed deals reported once (GlobalVariable fvg_d_<deal>) with profit (+swap+commission), open price, reason sl|tp|so|expert|manual, deal; status shown on chart via Comment().
- autotrade.py: test orders bypass enabled (blocked only by halt), stale queued test orders >15 min cancelled; placed in open_pos -> filled, placed missing -> cancelled, filled missing -> closed; v1 open_oids compat. explain() maps retcodes/notes to Russian; ea_state.last_error. Checklist (online, demo, placed, removed, semi) + ready + errors in /api/autotrade/state; ea.outdated if ver<2. Skipped logs have reason (disabled/halted/source_off/max_open), also for full-auto. Orders store digits (prices rounded). Стоп всё cmd_done marks placed->cancelled, filled->closed. daily_text/send_daily (config.daily_summary, default on) called from report.send_daily_report on cron runs; GET /api/autotrade/daily, POST /api/autotrade/daily/send.
- mt5report: tester 'Period' row parsed (report.period); compare returns period, period_from, closed{mt5,app,matched}, groups{open,pending,cancelled}, outside{before,after}; app metrics/app_only over closed in-period only; UI Mt5Report shows lines.
- datasync v2: SECTIONS settings/trades/breakouts/rules/vision/autotrade; merge = bulk ReplaceOne upsert by _id (trades fallback by key/id), never delete; imported ea_orders foreign=True, active -> status 'synced'; own orders never overwritten. Backup of selected sections before import/pull; restore replaces those sections (ea_orders only foreign). Key: settings.sync_key (POST/DELETE /api/sync/key); source endpoints /api/sync/remote/manifest, /api/sync/remote/data?col&page (X-Sync-Key); receiver /api/sync/remote-check, /api/sync/pull/begin, /api/sync/pull, /api/sync/pull/finish; self-pull blocked via settings.install_id. File: /api/sync/export?sections=, /preview (new/existing), /apply {sections}; v1 bundles still accepted. Not transferred: tokens, sync_key, install_id, autotrade enabled/full_auto/halted/token.
- UI: components/autotrade/EaConnect.jsx; components/sync/{SyncKey,SyncPull,SectionList,Fingerprint}.jsx; DataSyncPanel rewritten.
- Tests: backend/tests/test_autotrade.py (v2), test_datasync.py, test_mt5_compare.py, conftest.py (snapshot), ui_snap.py, manual_ea_sim.py. Run serially with -n 0.
- NEXT (user approved): second execution mode "API Bybit" (V5 TradFi perpetuals: stocks TSLAUSDT…, ETF SPYUSDT/QQQUSDT, commodities XAUUSDT/XAGUSDT/CLUSDT/BZUSDT, forex EURUSDUSDT…) alongside MT5. Bybit TradFi CFDs are MT5-only (not in V5 API).

## 2026-06 — Bybit API executor hardening (iteration 28 → 29 fixes)
- Executor can no longer brick: bybit_symbol/levels saved with 'sent'; 'sent' orders verified via realtime/history by orderLinkId (fallback: open position)
- Per-order error isolation (bad leverage/ticker rejects only that order; network errors keep it queued)
- SOCKS5 proxy supported (socksio==1.0.0 added to requirements.txt); any request exception -> readable error
- MT5 poll ignores Bybit orders/commands and vice versa; executor switch returns 409 while current executor has active orders (user choice)
- Daily stop enforced server-side for Bybit (MSK start-of-day balance); margin mode applied on first successful connection
- UI: Bybit wording/subtitle/hints, hidden MT5-only fields, Bybit symbol + rescaled levels in orders table, leverage clamp, readable 422 errors
- Tests: tests/test_bybit_exec.py (14), tests/test_bybit_exec_iter29.py (20), tests/test_bybit_api.py (20), tests/test_autotrade.py (25) — run modules separately with -n 0
- Backlog: P1 real-account toggle for Bybit API; P3 forward-test monitoring

## 2026-06 — Real Bybit account, Telegram alerts, ETF what-if (iteration 30)
- Bybit: separate demo/real key pairs (settings.bybit.keys), POST /api/autotrade/bybit/env (real needs typed word «РЕАЛЬНЫЙ», blocked while live orders); first real order -> status 'confirm', Telegram inline buttons x:ok/x:no + app banner, POST /api/autotrade/confirm/{oid}; then automatic
- at_alerts.py loop (60 s): active executor offline >5 min / restored / daily stop — one message per incident; toggle autotrade.alerts
- etf_compare.py: index signals (engine + W-breakouts) replayed on SPY/QQQ/DIA/IWM (TradingView H1, regular session) with scaled levels; POST /api/backtest/etf/run, GET /api/backtest/etf; panel on /stats
- Old queue (4 stale tests + GBPJPY) cancelled before live Bybit check
- Pending: live demo check once user enters proxy + demo key (Автоторговля → API Bybit) and says «готово»
- 2026-06: Live demo check BLOCKED on user's VPS proxy (demo key saved, executor=bybit, full_auto turned OFF for the test, semi-auto on). No-proxy error text now explicit; tinyproxy command also opens ufw 8888. Next: when proxy saved -> /autotrade/bybit/check, test order EURUSD, cancel via table, verify checklist, then user re-enables full auto.

## 2026-06 — One trade per pair + Bybit connection diagnostics (iteration 31)
- autotrade.one_per_pair (default ON): _enqueue skips (status 'skipped', reason 'pair_busy') when the instrument (engine/breakout ids normalised via _base) already has a non-test order in queued/confirm/sent/placed/filled; skip rows deduped per source/ref/reason; daily summary groups shown even on no-trade days
- POST /api/autotrade/bybit/diag (bybit_diag.py): demo+real hosts, direct and via proxy, raw status/body/retCode/CloudFront headers/outgoing IP+country, verdict, masked copyable report; UI BybitDiag in the Bybit block
- tests/conftest.py: autouse no-op trades.notify for in-process tests
- Phase 2/3 backlog: same-direction-only mode; Telegram reply on blocked «Вошёл»; deferred send after pair frees; per-group limits
- Live demo check still waits for the user's VPS proxy (server egress IP is US -> CloudFront 403)

## 2026-06 — Range take-profit cap (iteration 32)
- settings.engine.range_tp_cap {R-A: null|N, R-C: null|N} (default OFF); engine.setup caps range TP at N R (tp_capped stored, shown in Telegram signal)
- tpcap.py + GET/PUT /api/tpcap, POST /api/tpcap/run («Подобрать»: 7 variants off/1.5–5R, applies per strategy only if better on train 70% AND test 30%, else off); PUT blocked (409) while running
- History result (40 pairs, 3000 H4): no cap best — R-A +839R vs 2R +210R; R-C +1580R vs 2R +226R → both stay OFF
- UI: TpCapPanel on /settings under the engine panel
- Fix: PUT /api/settings engine patch now deep-merges (was wiping stop/stop_pair/range_tp_cap); EnginePanel no longer re-sends 'blocked'

## 2026-06 — AI assistant + «Вопросы и ответы»
- assistant.py: Claude Opus 5.5 (Emergent LLM key, adaptive thinking, max_tokens 8000), system prompt = help_kb.PRINCIPLES + FAQ + help_ui.json (all UI labels) + read-only secret-free snapshot of settings/autotrade/orders/forward/atsim; sessions in db.assistant_sessions, messages in db.assistant_messages (last 20 as context)
- API: GET /api/assistant/faq, GET/DELETE /api/assistant/sessions[/{sid}], POST /api/assistant/chat (SSE: event session → data {t} → event done)
- UI: floating ИИ-помощник button on every page (history, new chat, stop, markdown), page /help (search, section chips, «Спросить ИИ»); toasts moved bottom-left
- Tested: iteration_33 (backend 100%, frontend 100%)


## 2026-06 — Multi-tenant cabinets, billing, admin, guest demo
- tenant.py: contextvar user; TenantDB prefixes every non-shared collection with t<slug>_ (admin slug "" keeps legacy data, no migration). SHARED: users, login_attempts, payments, platform, tenant_tokens, candle_cache, bank_rates, cb_cache, cron_runs. Module states → PerUser / UserLock. tenant.each() runs crons/loops per active user
- auth.py: email/password (bcrypt, JWT cookies access 12h / refresh 30d, lockout 5/15min) + Emergent Google (/api/auth/google → own JWT). AuthMiddleware: public paths, 401/402(expired writes)/403(admin, blocked). GUEST MODE: no cookie + GET → admin showcase context, secrets redacted from JSON; writes → 401 «Войдите…» → frontend AuthDialog
- External callers per user: TradingView webhook by users.webhook_secret, MT5 EA by autotrade token, sync by sync key (tenant_tokens); own Telegram bot per user (users.tg_token, webhook /api/telegram/update/{user_id}); platform bot = env TELEGRAM_BOT_TOKEN (admin + Stars payments)
- billing.py: trial 7d; Stripe subscription Checkout (sandbox, managed payments), webhook invoice.paid renewals, cancel auto-renew; Telegram Stars createInvoiceLink subscription_period 30d via platform bot (pre_checkout + successful_payment); USDT TRC20 unique-amount invoice checked on TronGrid (status poll + engine-scan cron). Inactive users: crons/loops skip, EA gets no new ORDERs, UI read-only
- admin.py + /admin page: users with access/balances/executor/orders, orders across users, payments, extend/block/password, price/stars/trial/USDT wallet
- Telegram assistant: text in the connected chat (or /ask) → assistant.telegram_reply (session tg-<chat>)
- Cron jobs spawned detached (_spawn) so reloads aren't blocked
- Tested: iteration_34 (24/24), iteration_35 (36/36 guest + fixes), pytest 59 passed


## 2026-10 — Showcase, referrals, reminders, Stripe go-live, Pine admin-only
- showcase.py: public GET /api/showcase (admin backtest, 1% fixed risk, cached 10 min) → page /showcase «Результаты» (KPIs, time-scaled equity + drawdown, years, explainer, strategies, asset classes, best trades, CTA, disclaimer)
- Referrals: users.ref_code; link {origin}/showcase?ref=CODE (stored in localStorage fvg:ref, sent on register/google); friend gets +7 trial days; inviter +7 days once per friend on first real payment (stripe/stars/usdt), atomic via find_one_and_update; GET /api/billing/referrals; ReferralPanel on /billing
- Reminders: billing.remind_all() from engine-scan cron — 48h before access end, users without auto_renew and with Telegram chat, once per until (reminded_for); buttons: app_url/billing + Stars invoice link
- Stripe: claimable sandbox (test mode). Admin → Настройки оплаты shows mode + «Подтвердить аккаунт Stripe» (STRIPE_ONBOARDING_URL in .env). Tax mode: Stripe-managed (managed payments). Sandbox expires 2026-12-24 if unclaimed
- Pine Script (/api/pine, /pine, nav) admin-only; MT5 EA stays for all
- Header: nav labels hidden <1700px (icons + tooltips), no overlap; mobile no overflow; main centered max 1680
- Tested: iteration_36 (backend 13/13 + 59 regression; UI fixes applied after)

## 2026-10 — Referral leaderboard
- GET /api/billing/leaderboard (month ranking by friends who first paid this month, ties → who reached first; masked emails, "Вы"); billing.award_top() in engine-scan cron gives #1 of previous month +30 days once (platform award-YYYY-MM); LeaderboardPanel on /billing; self-tested (ranking, tie-break, idempotent award, sub_method untouched)

## Next / backlog
- Admin: enter USDT TRC20 wallet; claim Stripe account
- Parallelise per-user crons when user count grows
- P2: one-per-pair phase 2/3

## 2026-06 — MetaTrader 5 candle source + broker-realistic backtests
- EA renamed FVG_MT5_Bridge.mq5 v3 (any broker, incl. Bybit MT5): besides orders it pushes the broker symbol list (/api/ea/symbols) and H4/D/W candles (/api/ea/candles, server-time offset &off=); poll replies include SYMS|1 and NEED|sym|tf|from|count lines (mt5feed.lines). Not compiled in container — user must compile in MetaEditor.
- Per-user candle_source "mt5": candles.get_candles → mt5feed.get: MT5 store (per-tenant mt5_candles/mt5_series); symbol missing at broker → TradingView (source "tv"); terminal offline → MT5 bars + TradingView tail (source "mt5+tv"); TV bars flagged src=tv → blue shade on lightweight chart (MarketChart tvBar, badge) and Telegram mplfinance charts (charts._tvk). Live bar from MT5 forming bar, TV fallback.
- mt5map: auto mapping app instrument → broker symbol (aliases EURUSD.m, US500.cash, GOLD, #AAPL, GER40Cash…), overrides = autotrade «Свои названия символов». Broker-only symbols added as "MT5:<name>" (settings.mt5_extra / breakout symbols) or plain FX pair; Settings → «MetaTrader 5» panel (status, mapping, symbol browser with Движок/Пробои toggles). instruments.EXTRA gives pip/group for MT5 ids.
- execcost: «Исполнение как у брокера» (settings.exec_costs: enabled, deposit, risk_pct, delay_s, broker_only) for engine backtest and breakout history: lot from broker tick value/size & step, skip if < min lot (engine: not inserted, counted; breakouts: status no_lot, result_r None); net R = gross − (median broker spread + slippage 0.8·ATR14(H4)·√(delay/4h) on market entries and stop/timeout exits). Backtest prefetches deep MT5 history when EA online. broker_only filters symbols (409 if broker list unknown).
- Autotrade: order symbol auto-resolved from broker list; option broker_only (skip reason not_at_broker; test order 409).
- Simulator for tests: backend/tests/sim_mt5_ea.py. Tested: iteration_37 (backend 14/14, frontend ~95%, minor fixes applied).

## Backlog
- P1: user to compile EA v3 on a real broker and verify feed/offset; transition to live payments
- P2: per-group limits for one-trade-per-pair (reverse mode done)

## 2026-06 — Commission & swap in backtests, EA v4 diagnostics, «Разворот» mode
- EA FVG_MT5_Bridge v4: P| spec + symbol list carry swap_mode/swap_long/swap_short/swap3; P| also average commission per lot round-turn from last 90 days of account deals (LoadCommissions, -1 = none); poll sends &ferr= (last feed error). autotrade.EA_VERSION=4, mt5feed.EA_LATEST=4 (feed still works from v3).
- execcost: exec_costs.commission (manual per lot, used when MT5 history has none) and swap (bool). r = r_gross − (spread+slip)/risk − comm/per_lot + swap·nights/per_lot; nights = server-midnight rollovers ending Mon–Fri, ×3 on swap3 day; swap modes points / money / interest. Engine docs now store fill_t, close_t. Summary: avg_comm_r, avg_swap_r, comm_money, swap_money, comm_mt5. Backtest uses exec-costs config read at run start.
- Autotrade «Одна сделка на пару» pair_mode block|reverse: reverse = same-direction signal skipped; opposite closes/cancels the current order(s) via ea_commands and the new order waits (order.after; autotrade.waiting, also in bybit_exec._queue), auto-cancel after 15 min; max_open checked before reversing. skip_alerts: Telegram notice (reply to signal) for every skipped order + reversal notice. atsim replays reversals at H4 close (rules.pair_mode, reversed count).
- UI: ExecCosts commission input + swap switch; backtest summary commission/swap; MT5 symbols table «Комиссия/лот», «Своп L/S»; EaHints (auto hints from feed_err / ea_error / series errors + compile/connection FAQ); Autotrade pair-mode buttons + skip-alerts toggle.
- Tests: iteration_38 (testing agent, backend 12/12 fast tests; minor issues fixed after), tests/check_reverse.py, tests/test_iter38_comm_swap_reverse.py (run with -n0).

## 2026-06 — Fix: checklist step 4 (test order removed in MT5)
- Removing the test order by hand in MT5 never counted (step 4 verifies the app→EA command). Step now has «Снять из приложения» button (action=oid of live test order) and a hint when the order was removed manually in MT5/Bybit; texts clarified. Repro script: backend/tests/check_step4.py.

## 2026-06 — Virtual test strategies (Statistics → «Тестовые стратегии»)
- backend/vstrat.py: calculation only. Mirror of closed engine + breakout history signals (atsim.signals): same entry/time, opposite direction, stop beyond nearest opposite H4 fractal (fractals p=2, last 80 bars) + buf% ATR14, take = tp_mult × stop, walk H4 up to 300 bars (SL first in same bar, timeout = close). Exec costs via execcost.cost. Best buffer per instrument from grid 0..100 (+ user buf) by money at autotrade risk % (fixed risk, pre-filtered signals excluded). Portfolio via atsim.replay (same risk/limits). Settings key vstrat {buf_pct, tp_mult}; result in per-tenant collection vstrat {_id: last}. API: GET /api/vstrat, PUT /api/vstrat/config, POST /api/vstrat/run.
- UI: Statistics tabs (stats-view-main / stats-view-virtual), VirtualStrategies.jsx (controls, 3 cards, equity chart, per-symbol table, base stop +N% ATR -> engine sl_buf_atr), MirrorCard.jsx on main tab, VsEquity.jsx. Tested iteration_39 (backend 90%, frontend 95%; off-grid buffer bug, empty-curve axis, stale-config hint fixed after).

## Iteration 40 (2026-06) — Heatmap: «Прибыль $» + disable red cells
- Heatmap tab «Прибыль $» (default): per cell $ = Σ R × fixed risk (AtSim deposit × autotrade risk %); red = negative
- Toolbar on top: «Отключить красные» (no confirm) → pair|strategy combos into engine.blocked (no signals → no autotrade/Telegram; atsim engine_off → excluded from backtest «как в автоторговле»); «Включить всё» for visible rows; power icon per cell toggles one combo
- Disabled cells stay visible (striped, full history values); POST /api/heatmap/toggle {keys, off} (validated symbols/strategies, logged in prune log kind=heatmap)
- Tested: iteration_40 100% (backend+frontend)

## Iteration 41 (2026-06) — Backtest hang fixes
- tvfeed.fetch_tv: TradingView critical_error/series_error/protocol_error raised at once (before: endless loop on heartbeats → backtest stuck forever); 40 s hard deadline per request
- mt5feed.prefetch: series done when bars ≥ want, EA error, or both tries used and last deep ask answered/older than 90 s (before: incremental asks kept it "pending" → fixed 5-min wait every run); stall exit after 75 s without progress; deep asks spaced by deep_at (open charts no longer block deep history)
- /api/backtest/status: run left "running" after a server restart is marked failed («прерван…»)
- Verified: bad TV series fails in 1.7 s; MT5 prefetch instant on repeat runs, ~65 s when deep history needed (was 300 s); 68-pair TV backtest 3 min
- Pending from user: heatmap «Предпросмотр эффекта» options (where to show, how to count, extras) — question asked, not answered yet

## Iteration 42 (2026-06) — «Наборы» (named settings releases)
- Top menu «Наборы» (/presets): «Сохранить релиз» (name, auto «Релиз от …» in browser time) snapshots main-strategy settings: engine params/enabled/blocked, disabled_pairs, pruned_blocked, groups, pairs, limit_cancel_bars, risk limits, autotrade rules (risk, max_open, daily stop, one per pair, pair mode, sources, broker_only), exec_costs, bt_deposit — never EA token/executor/enabled/Bybit keys
- One-click set buttons apply instantly (active set highlighted, Δ vs current); cards by date: rename inline, «было → стало» vs previous release, backtest result at save (engine trades filtered by the set's on/off rules + «как в автоторговле» return/DD), overwrite with current, delete (confirm); compare any two releases or with current (metrics + diff)
- backtest_runs store a settings snapshot; release shows a warning when its params (other than switching cells/pairs off) differ from the last backtest run; save/overwrite blocked while a backtest runs (409)
- API: GET/POST /api/presets, PATCH/DELETE /api/presets/{id}, POST /api/presets/{id}/apply|overwrite, GET /api/presets/compare?a=&b= (id|current); collection presets (per tenant)
- Tested: iteration_41 100% (backend 16/16, frontend all flows); follow-ups self-tested

## Iteration 43 (2026-06) — Journal $, server indicator, AI photo in backtest, test-strategy reports
- Journal: columns Итог $ (source: MT5/Bybit real profit from ea_orders, «модель» = backtest broker model cost.pnl, «≈ R×риск» estimate, «открыта»), Тейк $, Стоп $, Комиссия $ (specs comm_lot or exec_costs.commission × lot), Лот, Плечо (EA account leverage / Bybit leverage) — GET /api/trades?money=true (money.py)
- Header ServerStats (all users incl. guests, 10 s): DB size (dbstats storage+index), free disk %, free memory % (cgroup aware), CPU % (cgroup cpu.stat) — GET /api/server/stats (sysstats.py)
- Backtest «Фото-анализ ИИ в расчёте бэктеста» (BtVision.jsx in BacktestPanel): settings.bt_vision; vision.tag_backtest scores engine_bt trades (trade.vision.p) with current model in a subprocess (ResNet ≈5–15 min for 7.5k trades; auto after backtest run / model training when on); cut = p < main threshold (pairs of photo filter or all) → excluded in /api/stats, trade explorer, atsim (reason «vision»), presets results; threshold input shared with live filter; in-sample warning
- Test strategies: removed «Стоп основной стратегии → Применить к основной» (it changed engine sl_buf_atr); per test strategy report (tabs Общий/Лучший стоп): tiles, read-only heatmap ($ default), equity portfolio + per pair, slices — vstrat stores report:1/2, GET /api/vstrat/report/{1|2}; shared components/stats/Report.jsx used by main Statistics too; vstrat KeyError (best_buf None) fixed
- Tested: iteration_42 backend 11/11, frontend 100%

## Iteration 44 (2026-06) — Margin in backtest + close review in Telegram
- AtSim replay cross-margin model (atsim.margin_cfg/_margin/replay mg): margin = risk×entry/|entry−sl|/leverage; equity = balance + floating P&L at H4 closes (candle_cache first, 30-min cache); skip reason «margin» when margin level after entry < max(MC,100)%; result margin {min, t, level, series (keeps min)}; leverage/MC from MT5 EA (poll now sends &mc &so &somode &margin → ea_state.mc_level/so_level/so_mode/margin_used), manual fallback settings.bt_margin {on, lev, mc} via PUT /api/atsim/margin; UI MarginBlock in AtSimPanel (switch, inputs, min distance, chart); presets include bt_margin
- close_review.py: on engine tp/sl close trades._close_notify → AI review (assistant MODEL via LlmChat) + single backtest-verified advice (block losing combo n≥10; best stopopt variant; best tpcap) with gain R/$; Telegram message adds text + URL button «📈 Открыть график и разбор» → {user app_url}/journal?trade=<id>; Journal opens drawer from ?trade=; TradeDrawer CloseReview block (build/rebuild, apply advice)
- API: GET/POST /api/trades/{id}/close-review, POST /api/trades/{id}/advice/apply (GET /api/trades/{id}/review is the older trade-explorer review — do not reuse that path)
- Tested: iteration_43 (route collision found & fixed by renaming to close-review; min point kept in series; plural text); self-verified TradeCard opens
- NOTE: EA file updated (sends MC/SO levels) — user must re-download & recompile FVG_MT5_Bridge.mq5 for MT5-sourced Margin Call level

## 2026-06 — Header layout
- Server stats / Emergency pause / Profile moved from top nav row to a separate thin row under the menu (not sticky, scrolls away). Nav now has full width.

## 2026-10 — Margin Call guard in backtest
- Statistics → «Учитывать маржу»: «Защита от Margin Call» (порог = запас до MC 
## 2026-10 — Margin Call guard in backtest
- Statistics → «Учитывать маржу»: «Защита от Margin Call» (порог = запас до MC, режимы skip/close/replace). Worst = lowest total R of src|symbol|kind over whole backtest. Checked on every H4 close (atsim.replay sweep). As-auto stats/trades apply R of guard-closed trades.
- Persistent H4 price store bt_prices (per tenant, background fill, stored closes never change) + datasync section "prices"; SETTINGS_KEYS add bt_deposit/bt_vision/bt_margin/exec_costs; fingerprint.bt summary to compare preview vs prod. bt_margin.manual ignores MT5 leverage.
- Floating P&L = 0 for unfilled limits; margin series sampled every H4.
- Tests: backend/tests/test_iter44_margin_guard.py (12 pass), iteration_44 frontend pass.

## 2026-10 — «$ с ростом баланса» toggle
- Setting usd_compound (default on, synced). Journal $ (money.enrich): backtest → risk at entry from atsim replay (atsim.risk_at), live → 1% of MT5 balance (anchored growth) else paper balance (bt_deposit grown by closed source=live trades). Broker-model (sim) lots scaled. Heatmap stays fixed risk. VsReport «Итог $» uses replay growth when on; close review gain_usd uses current risk.
- API: GET /api/money/basis, PUT /api/money/compound. UI: journal/CompoundToggle.jsx. Tests: iteration_45 pass.

## 2026-10 — Live Margin Call guard (MT5)
- live_guard.py: same switch/threshold/mode as backtest (bt_margin.guard*). Reserve = (equity − used×MC)/equity from EA poll (equity, margin_used) + estimated margin of queued/sent/limit orders. Entry check in autotrade._enqueue (skip → ea_orders skipped reason margin_guard; replace → closes worse-scored orders, new order waits via 'after'). sweep() on every EA poll (close/replace): closes/cancels worst (atsim.scores = total R src|symbol|kind) until restored; Telegram notice; guard_log collection.
- API GET /api/autotrade/guard; UI components/autotrade/LiveGuard.jsx on /autotrade (MT5 only). Tests: iteration_46 pass, /tmp/lg_test.py.

## 2026-10 — Guard v5: early warning, Bybit, exact MT5 margin
- live_guard: per-executor snapshot (MT5: ACCOUNT_MARGIN + pm exact shares; Bybit: totalInitialMargin incl. open limits, pm = positionIM / qty×price÷lev). Telegram warning once at reserve < pct+10 (reset ≥ pct+12, ea_state.guard_warn). Sweep counts only sent orders (not queued).
- MT5 EA v5 (EA_VERSION=5): poll &pm=oid:margin; server sends CHECK|oid|sym|dir|type|entry|sl, EA reports status=margin (lots, note=margin) → poll decides via live_guard.check_order (send/skip/wait). Old EA → estimate at enqueue.
- Bybit: place() → check_order with exact need; tick → _guard (pm + sweep). Test script backend/tests/manual_live_guard_v5.py (iteration_47 pass).

## 2026-10 — Take-profit grid («Сетка закрытия»)
- autotrade cfg grid / grid_rec. grid.py: levels 70/77.5/85/92.5/100% of TP, weights 70/7.5×4, SL→BE after L1. Background replay of every closed backtest trade (trades.grid / breakouts trade.grid {v,hit,r net}) on H4 OHLC; atsim._apply_grid swaps R when on (all or recommended pairs = positive gain, sorted); stats/trades as_auto apply grid_r (badge «сетка»).
- Live: _enqueue adds grid + grid_levels; MT5 EA v6 (EA_VERSION=6) GRID|oid|L1..L4|lots → PositionClosePartial + BE; partial deals reported status=partial (profit accumulated). Bybit: reduce-only limits after fill + BE when size shrinks.
- API GET /api/autotrade/grid; UI components/autotrade/GridPanel.jsx in Autotrade settings.

## 2026-11 — Custom grid, trailing, per-strategy recs, OOS, open P/L, BO in Journal (iteration 49, all passed)
- Grid params in Autotrade (grid_cfg: first_pct, first_at, steps, far ≤300%) — rest spread evenly to the far target (= new order TP); toggles «Безубыток» and «Трейлинг-стоп» after the first part (trail_r default; per combo trail_map).
- grid.py V2: replay per trade for trailing 0.5/0.75/1/1.5/2/3R (trades.grid.t), sig-based recompute in background.
- Statistics → GridRecPanel: per pair×strategy recs, apply per row / all (grid_keys + trail_map, used with «Только выбранные связки»), «Проверка на новых данных» (grid_oos: pick on 1st half, show 2nd half) + «Снять сетку, где минус на 2-й половине» (/autotrade/grid/oos-drop).
- EA v7: GRID2 line (any grid, BE/trailing), pp= floating profit per position. v6 still gets default grid only. Bybit: reduce-only parts by grid_cum, BE/trailingStop after first part, unrealisedPnl stored.
- /api/positions/open + OpenPositions panel in Terminal and Statistics (broker $ if reported, else R × risk).
- BUG FIX: breakout (W) MT5 orders (e.g. XAUUSD) were missing in Journal — /api/trades now merges live breakouts (strategy BO «Пробой W», deduped), opens BreakoutCard.
- Backlog: Journal $ display confusion (live vs backtest balances) — awaiting user choice; live payments.
- 2026-11: grid_cfg.rr_on / rr_max (default off, 2.1): grid only on trades with planned R:R at entry < rr_max (AND with «Только выбранные связки»); applied in backtest (_apply_grid, grid.rr_ok), recs table and live grid_fields; no replay recompute needed. Self-tested via curl + screenshot.
- 2026-11 (iteration 50, passed): grid_cfg.range_only («Сетка только для боковых стратегий» R-A/R-C); gridopt.py «Авто» — mode switch grid_auto (re-picks after each backtest via backtest.py hook / data_sig, manual grid fields locked, 409 on manual grid changes) + «Подобрать сейчас» (/autotrade/grid/auto/run); vectorised replay (numpy, == grid.sim), coordinate search of levels/steps/far/BE/trail + per-combo trail + R:R threshold + combos for max sum R; losers 30–80% histogram; ideas with «Внедрить» (/autotrade/grid/auto/accept/{id}); respects grid_oos (pick on 1st half). wtarget.py «Цель — W фрактал» (wtp, wtp_strats): nearest unswept W fractal ≥1R else old TP; live in autotrade._enqueue; backtest via grid.w replay (grid V3) + atsim._apply_wtp; /autotrade/wtp.
- 2026-11 (iteration 51, passed): tuner.py «Автонастройщик» (Autotrade page top, TunerPanel): hypotheses (risk, max_open, daily stop, one per pair/reverse, sources, W target per strategy, grid levels/BE/trail/R:R/range/combos, disable losing combos) applied to the incumbent, accepted only if better on 1st half and not worse (−5%) on 2nd; three variants (R / profit log / balanced min-ratio); optional engine params stage (in-memory backtest per hypothesis, ~2.5 min each); /api/tuner, /tuner/run, /tuner/stop, /tuner/apply/{r|usd|bal} (writes autotrade cfg, engine.blocked, bo muted, engine params → backtest rerun; grid_auto off).
- 2026-11 (iteration 52, passed): Tuner now 5 variants: r, r67 «R + баланс (ближе к R)», r33 «R + баланс (ближе к балансу)», bal, usd (obj = w·R_norm + (1−w)·balanced).
- 2026-11 (iteration 53, passed + fixes): Tuner 7 variants r, r80, r60, r40, r20, bal, usd (intermediate search budget 300s/400s); /tuner/apply validates against tuner.VARIANTS (old r67/r33 results need a new run). Self-analysis: click a diagnosis row → TagDrill sheet (GET /api/self/tag/{tag}?source) — instrument type & strategy shares with lift, stacked R chart (type × strategy; recharts upgraded to 3.10 for correct sign stacking), insights, «закрывать раньше» (best +kR full/50% close picked on 1st half, kept if 2nd half also gains; MFE-based) and «увеличить ставку» (type×strategy expectancy ≥ max(1.3·avg, avg+0.1) in both halves → ×1.25/1.5/2). tagdrill.kind_of: forex/metals/commodities/indices/stocks/crypto. Dashboard counters clickable → StatusGroups sheet (GET /api/trade-groups?status=open|pending|closed|cancelled|skipped_risk|charts). Manual close: POST /api/autotrade/close/{oid} {share 25|50|75|100} (by oid; partial only MT5 with EA v8 — EA_VERSION=8, PartialOid, poll refuses partial to EA<8), PositionActions on Advisor (AdvisorPositions, GET /api/advisor/positions) and Autotrade orders (cmd_pending flag). Test seeder: backend/tests/seed_advisor_orders.py [clean].
- 2026-11 (self-tested curl + screenshots): Terminal close buttons. OpenPositions rows get «Закрыть», new PendingLimits panel (GET /api/positions/pending) with «Снять»; both via CloseTradeButton → POST /api/positions/{main|bo}/{id}/close (positions.manual_close): broker order (ea_orders ref, ACTIVE) gets a full close command via autotrade.manual_close; journal trade closed at current price → status closed, outcome manual, manual:true, manual_r (result_r stays None so strategy stats ignore it); limit → cancelled «снято вручную»; BO → trade.status manual (BO_STATUS manual→closed) / cancelled. process_event ignores events for manual trades; daily report lists manual closes separately; Journal shows manual_r with «вручную». Seeder: backend/tests/seed_manual_trades.py [clean].
- 2026-11 (self-tested): TagDrill MFE histogram (tagdrill._mfe_hist, EDGES 0..5R+, frontend self/MfeChart.jsx: Y = MFE bucket in R, X = trades; each bar split into top half by strategy, bottom half by asset type with % labels). stratLabel() in lib/api.js — full strategy names (e.g. «S1 Коррекция W→H4», «BO Пробой W») in Journal, Terminal tables, limits, status groups, trade explorer, showcase, engine panel, trade menu, TagDrill; Telegram messages (trades.py, server.py new signal, report.py) use STRATEGY_NAMES. Preview ↔ site: sitecompare.py + Settings → «Превью ↔ сайт» (components/sync/SiteCompare.jsx): POST /api/sync/site/compare (table of settings/autotrade/vision diffs incl. list only_here/only_site + backtest totals from remote manifest fingerprint) and POST /api/sync/site/copy (backup, exact copy of @settings/@autotrade/@vision from site — missing keys unset, AT_SKIP kept; restore via «Вернуть как было»); url+key remembered in settings.sync_remote (hidden from /api/settings). Uses existing /api/sync/remote/* on the site, so no site redeploy needed.



- 2026-11 (iteration 52, passed): «Советник» page (/advisor). advisor_facts.py (open MT5 ea_orders filled/non-bybit/non-test/non-foreign grouped by instrument; H4/D/W structure, fractals, FVG, momentum, history pair×strategy, 4h continuation stats), advisor_news.py (TradingView economic calendar + Investing RSS + Google News, 20-min cache), advisor_free.py (rule-based scenarios + advice), advisor.py (paid AI via emergentintegrations: claude-sonnet-5-5, gpt-5.6-terra, gemini-3.1-pro-preview + fast haiku/gpt-5.4-mini/gemini-3-flash; cost = tokens × list price table MODELS (estimate), per-forecast cap with pre-call budget → skipped; paid frequency every_h; Telegram summaries; main scenario checked 4h later on H1 (dir_ok/hit/inv); daily free-vs-paid comparison at 21:00 MSK via daily-report cron; hourly via bank-rates cron (:15)). Collections advisor_runs, advisor_fc, advisor_daily. Paid add-on billing: users.advisor_until; /billing/advisor/stripe/checkout (one-time, lookup fvg_advisor_30d), /billing/advisor/stars/link (payload adv:), /billing/usdt/invoice?product=advisor; admin cfg advisor_price_usd(15)/advisor_stars(750)/advisor_max_cost(0.10 ceiling for users); admin tab «ИИ-советник» (/admin/advisor-spend), «+ ИИ» extend button. Admin = paid always (platform key).


## 2026-11 — «Торговать по графику» + таблица настроек в «Наборах» (iteration 54: backend 16/16, UI ok, fixes applied)
- chartgrid.py: per pair × strategy zone = narrowest MFE interval (R) with half of trades that went ≥0.3R; 5 (or 4) equal parts at zone quantiles 10/30/50/70/90% × correction k (√(ATR/risk ÷ hist median) 0.85–1.15 × phase 0.9–1.1, total 0.8–1.2), capped < 95% of planned R:R; <15 trades → asset type × strategy; min lot → fewer parts. Backtest: walk-forward (levels only from trades closed before setup), replay via grid.sim (+ W-target variant); trades.cgrid / breakouts.trade.cgrid; summary db.cgrid {_id:last} (rows, rec = gain on both halves).
- autotrade cfg cgrid (bool) + cgrid_cfg {levels, be, only_gain}; _enqueue uses chartgrid.order_fields (overrides normal grid). atsim._apply_cgrid before _apply_grid; res.cgrid {applied, final, final_off, taken_r, taken_r_off}.
- Open positions: GET /api/cgrid/preview/{oid}, POST /api/cgrid/apply/{oid} (queued → fields; MT5 placed/filled → CMD tp:PRICE, needs EA v9; Bybit filled → tp_move). EA FVG_MT5_Bridge v9 (SetTpOid) — user must re-download & recompile. EA_VERSION=9, TP_VER=9.
- API: GET /api/cgrid, PUT /api/cgrid/config, POST /api/cgrid/run. UI: Self-analysis ChartGrid panel; «По графику» button in Terminal open positions, Autotrade orders, Advisor positions.
- Presets: AT_KEYS add grid/grid_rec/grid_cfg/grid_keys/wtp/wtp_strats/cgrid/cgrid_cfg (_common ignores keys absent in old releases); GET /api/presets/{pid}/table (sections, release vs current, hints R/$ from preset_hints.py); UI SettingsSheet (polls 5 s, «Только отличия»).
- Tests: backend/tests/test_cgrid_iter54.py, seed_cgrid_ui.py.

## Backlog
- P1: transition to live payments (on request); Journal $ display confusion
- P2: tuner ignores «По графику»; per-instrument history adjustments by session/weekday

## 2026-11 — Витрина = Статистика «Как в автоторговле» (self-tested curl + screenshots)
- showcase.py: admin cabinet atsim.run(): backtest engine trades minus excluded_main, R from grid_r/guard_r (= /api/stats?source=backtest&as_auto=true), cut at first live setup; then live (forward) trades. Curve keys r_bt / r_fwd; basis {fwd_start, n_fwd, n_bt, fwd_r}.
- New balance block: atsim compounding $ curve (deposit, risk %, incl. W breakouts) up to forward start, then forward trades compounded at risk %; log-scale chart (components/showcase/BalanceChart.jsx), ReferenceLine «форвард».


## 2026-11 — Explain / Pure mode / Day history (iteration 55 passed) + Showcase tabs = Statistics
- explain.py/explain_rules.py (/api/explain/system, /api/explain/trade/{main|bo}/{id}; BO without trade → 404), About.jsx (/about «Описание»), TradeExplain in drawers.
- puremode.py (/api/pure GET/POST {on}) — disables all overlays, restores exact copy; dayhist.py (/api/settings-days, POST /{day}/rollback → now re-runs backtest; backup release name has time).
- Showcase REPLACED: GET /api/showcase?source=all|backtest|live == /api/stats?source=..&as_auto=true (shared atsim.as_view), balance == /api/atsim (null on live). Cache keyed by atsim result id + 15 s TTL, asyncio lock. UI tabs showcase-source-*; stale-response guard; month ticks for short periods.
- Journal: source tabs Живые/Бэктест/Демо (journal-source-*, default live, localStorage) — no mixing live and backtest $; CompoundToggle basis text per tab.
- Production (https://quantumtrade.app) redeployed BEFORE showcase tabs/journal tabs → needs another redeploy.

## 2026-11 — DB stability, chart labels spread apart, built-in Telegram assistant (iterations 56–57)
- MongoDB WT_PANIC root cause: local mongod (preview) runs with 1024 open files; twin sim test cloned DBs via $out (≈1100 tmp.agg collections) → EMFILE → abort. Fix: core.lift_mongod_fd_limit() raises mongod soft nofile to 65536 at startup and every housekeeping tick (5 min). twin.py uses $merge into one collection (no tmp collections). heavy.py workers are pure-CPU (no DB in children). Twin sim re-run: ALL OK, peak 621 fds, no crash.
- Labels: frontend components/chart/PriceLabels.jsx — dodge() (line/zone names at right edge, 18px gap, top band = measured toolbar height, leader lines), placeMarks()/MarkLabels (trade marker texts, offset grows with bar spacing, dense clusters drop text but keep the arrow). Used in MarketChart (Terminal/TradeDrawer) and ExplainChart; Schematic dodges its line names. Backend charts.declutter also avoids fixed transAxes boxes and draws leader lines; position boxes flip left near the right edge.
- Full screen everywhere: MarketChart wrapped in ChartBox (state tf/strategy/drawMode lifted so it survives open/close; expand button bottom-right; first Esc cancels draw mode), MfeChart (axis+legends inside), Schematic, TradeDrawer Telegram images + breakout chart image → FullImage.
- Telegram assistant = built-in, NO external AI (tgbrain.py): intents статистика/по стратегиям/лучшие пары/позиции/ордера/сигналы/инструмент (marketctx + price PNG)/база знаний (help_kb FAQ+PRINCIPLES+help_ui search) with charts via aicharts.render. Only paid subscribers (paid_until > now; trial refused), 30 questions/day per user (MSK day, atomic find_one_and_update, refund on failure), admin unlimited. In-app web assistant still uses Claude (unchanged). Test: PYTHONPATH=/app/backend python3 backend/tests/manual_tg_brain.py.
- Next: redeploy production to ship this.

## 2026-11 — Position cards finished, MT5 order gaps, wrong-instrument prices, manual-close stats
- Position cards (poscard.py/posexec.py): Telegram callbacks p:* → early-exit grid (6 levels ±10% of exit), cancel point, stop −10% profit, reversal 180° with confirmation (also right under the emergency message). Alerts: TradingView calendar high+medium news ≤60 min, sharp move = hourly move above 99th pct of instrument's H1 history (warning 95th against), opposite H4 FVG; each type ≤ 1 per 15 min.
- MT5 not opening all positions: queued orders whose app trade had already closed stayed queued forever → blocked pair (pair_busy) and max_open. autotrade.drop_orphans() in _enqueue, MT5 poll, Bybit queue.
- Prod NGAS entry 6.88: resolver mapped NGAS → broker stock NG (NovaGold, MetaQuotes-Demo has no natural gas). Fixes: mt5map skips stock-path symbols for FX/commodity/index; mt5feed.scale_ok (price ratio vs TradingView 0.8–1.25, else mapping dropped, db.mt5_scale); setup guard in process_event (entry >15% outside TV H4 range → status data_error); datacheck.py hourly audit of live+backtest (180d) → data_error + broker orders cancelled/closed; GET /api/datacheck (no guests). Orders to a mismatched broker symbol are skipped (not_at_broker).
- Manual closes: result_r = manual R (old ones backfilled) → counted in overall stats; Statistics panel «Ручные закрытия» (manual vs auto, by strategy). Manual close refuses without a price (before sending the broker command).
- Tested: iteration_58 (backend 100%, UI race fixed after report).

## Backlog
- P1: user to set real NatGas symbol in «Свои названия символов» if broker has one
- P2: breakout (bo) manual closes into BO stats; Stripe live mode on request

## 2026-11 — «Наборы»: синхронизация превью ↔ сайт
- presetsync.py + PresetSync.jsx (panel preset-sync-panel): direction Сайт→Превью / Превью→Сайт, «Показать различия» (sitecompare.compare), then «Копировать» with confirm. Receiver saves «До синхронизации · дата» set, backup (Перенос данных → «Вернуть как было»), copies all settings + autotrade rules + photo filter (keys/tokens/enabled/executor kept), optional backtest trades + breakout history + rule packages (replaced: merge + remove missing), then saves «С сайта · …» / «Из превью · …» set.
- Pull = read the other side by its transfer key; push = POST /api/sync/remote/receive on the other side (its key), which pulls back from here (this install's key, auto-created). Status: /api/presets/sync/status?direction=. Push requires the site to run this build (publish first).
- Tested in preview with the test-user cabinet as the «other side»: pull (44 diffs → 0) and push with extra (trades/breakouts/rules replaced), presets created.

## 2026-11 — Терминал: оценка советника по каждой позиции
- positions.open_positions / pending_positions → row "odds" via poscard.row_odds (posodds group odds; pending at state 0R): p_tp %, p_ex %, exit_r, exit_px, exit_usd (broker $/R or R × current risk), early_on, rev.
- UI components/positions/PosOdds.jsx: columns «До цели», «Ранний выход», «Выход R / $» in open positions and limit orders; buttons «Ранний выход»/«Отменить выход» (poscard act early_on/early_off → 6 closing orders) and «Развернуть» with confirmation (act rev). Without an opposite-imbalance signal the reversal is mirrored: market, stop 1R (original risk), take same R:R (posexec._mirror).
- Self-tested in preview with seeded position (UI + act API), cleaned up.


## 2026-11 — Терминал: объём, залог, тейк в R и $
- positions._sizes → row "size": lots, value_usd (MT5: lots × tick_value / tick_size × price; Bybit: qty × price; else $/R × price ÷ risk), margin_usd (exact: EA pm per position / Bybit qty × entry ÷ leverage; else value ÷ account leverage, marked ≈), tp_r and tp_usd.
- UI SizeCells (PosOdds.jsx): columns «Лот, $» (объём + лоты, залог) and «До цели R / $» in open positions. Self-tested in preview (seeded position).

## 2026-11 — Рейтинг пар, места, стабильность, совет «держать / закрыть»
- pairrank.py (GET /api/pairrank, cache 10 min): closed backtest+live trades + BO backfill, TV names merged to app symbols; $ = atsim.risk_at (as «Как в автоторговле»), live broker profit when known. Score = ½ percentile(avg R, avg $) + ½ percentile(total R, total $); stars 1–5 by 0.5, ≥10 trades, losing in R or $ ≤ 2★; places for pairs and pair+strategy; stability = ½ profitable months + ¼ low spread + ¼ short losing streak; per instrument advisor accuracy (posodds walk inst|base) and reversal after first opposite H4 FVG (posodds OPP column, V=3) with base loss rate.
- verdict.py: factors ev (25), p_tp (15), imbalance run with/against (15), first two opposite imbalances vs entry imbalance (10), reversal after opposite (10), state vs exit/cancel points (10), pair stars (8), combo stars (7); advisor factors × trust (acc/65, ≤1). ≥+10 hold, ≤−10 close.
- Terminal: Место пары, Пара + стратегия, Тейк по цели (R · $ · вероятность), Разворот после встречного (+ «есть»), Совет popover. Pending: places + reversal. Statistics: PairRank panel (3 tabs, sortable).
- Tested: iteration_59 (backend 12/12, frontend 100%); minor notes fixed (2★ cap R or $, no force recompute, neutral rev without data, «мало данных», sticky pair column, sort direction toggle).

## 2026-11 — «Разворот после встречного»: знак «сильнее» и вероятность разворота сейчас
- posodds V=4: OPPX column (max opposite FVG / entry imbalance; ref_imbalance = setup-bar FVG or last same-direction FVG ≤6 bars before), model "rv" arrays; rev_now(kd, st, base, strong, r_now) = share closed ≤0 among trades with opposite FVG (stronger or not, as now) that reached the current state; levels pair → kind|strategy → kind → all (≥30).
- poscard.reversal (cache 10 min per position) used by Terminal rows and Telegram; _rev_alert: «🔻 Вероятность разворота сейчас N%» when ≥60%, ≤1 per 15 min, repeat only if +5 points or after 1 h; buttons «Ранний выход» / «Развернуть на 180°».
- Terminal RevCell: «есть» (opposite formed), red «↓/↑ сильнее» (stronger than entry), «разворот сейчас N% · HH:MM» when ≥50%. Verdict rev factor uses the live probability vs pair's usual loss rate.
- Tested: tests/manual_revnow.py (levels, alert thresholds), API rows, model rebuild in preview.

## 2026-06 — Forecast scope & wording (iter61)
- Daily/weekly forecast now covers ONLY pairs with open positions and live limit orders (scope=positions); fallback to main pairs (scope=all) when none.
- Joke/metaphor phrases removed; texts = numbers + 1–2 business phrases; strict mode localised (лонг/шорт, держать/закрыть); UI toggle «Кратко/Подробно».
- Limit orders shown per pair (entry, ATR distance, in/out of expected range, TP odds). Stored older docs re-rendered on read.
- Day news limited to the current MSK calendar day (datetime compare); on_tick marks «sent» only after a successful run.
- Top nav: labels shown only when they fit (ResizeObserver), otherwise icons — no clipping at any desktop width.

## 2026-06 — Branding / SEO cleanup
- index.html: title «QuantumTrade», lang=ru, ru meta description + og/twitter tags, own favicon.svg (logo squares).
- Platform scripts (emergent-main.js, posthog → ap.emergent.sh) wrapped in <% if NODE_ENV !== production %> — present only in preview dev server, absent from production build (verified via yarn build).
- Remaining (functional, not public text): Google login redirect via auth.emergentagent.com.

## 2026-06 — «После тейка» analysis (iter62)
- posttp.py: per pair / strategy / pair×strategy from backtest+live+BO backfill take-hit trades: share that ran ≥1R beyond the take in 5 trading days, avg/median extra move, % back below take (≥0.1R) and depth, % back to entry, price after 5 days, replay of holding (target = take + avg extra move, stop at BE) → advice hold/close. Daily rebuild (ensure 24h), GET /api/self/post-tp, POST /api/self/post-tp/refresh.
- UI: Самоанализ panel (tabs pairs/strategies/combos, click row → conclusion); Terminal/Stats open positions column «После тейка» with popover, new target price & BE stop.
## 2026-06 — Breakeven on/off (main engine)
- engine.be_on (default True). Off: engine.walk emits no breakeven (live journal, backtest, self-analysis), autotrade sends be=0 for new MT5/Bybit orders, EA poll stops sending MANAGE lines, Bybit BE move skipped — applies to already open positions too. UI switch in Settings → Движок (engine-be-on). Labels added to presets/sitecompare.

## 2026-06 — Self-analysis toggles (iter63/64)
- selftoggles.py: per-recommendation switch, «применить всё», weakness (leak) off switches → engine.skip / target / be_skip; act on live engine, backtest and self-analysis. Shared changes held by another enabled advice are not reverted (old value inherited).
- PostTpPanel: auto-apply all positive «после тейка» advice (POST /api/self/post-tp/apply).

## 2026-06 — Strategy tester by words (iter63/64)
- tester_dsl.py (safe JSON DSL: indicators, FVG, fractals, HTF filters, stop/target/BE/time exits) + tester.py (Claude builds/refines spec from Russian text, TradingView history up to 5 years selectable, simulate, metrics, equity, R histogram, slices, strengths/weaknesses, AI review, chart with trades capped at 6000 candles, add/remove trades to common history atomically as a separate strategy).
- Routes /api/tester/* in tester_routes.py; UI /tester (tab «Стратегии»). TradingView limits: H4 ≈ 3.9 years, D1 full 5 years — coverage shown per symbol.

## 2026-06 — Bybit testnet scoring (iter63/64)
- testnet.py: independent executor (tn_orders), modes off/main/tester/both, main-engine setups (trades.process_event) and tester live signals (15-min scan) → market/limit with exchange SL/TP, BE move, closes on app exit, PnL/R per source. One trade per symbol. Proxy: own or main Bybit proxy.
- Keys: vault BYBIT_TESTNET_API_KEY/SECRET (owner fallback) + in-app keys window (PUT/DELETE /api/testnet/keys, checked immediately, app keys override vault).
- KNOWN: preview cannot reach Bybit — stored proxy 81.199.113.232:3696 refuses connections (main Bybit last OK 2026-10-25), direct is geo-blocked. Executor verified only with fake Bybit (tests/manual_testnet_mock.py).

## Backlog
- P1: working proxy for Bybit (main + testnet) — user to supply new proxy.
- P2: testnet trailing stop for tester strategies; compare testnet vs journal results per strategy.

## 2026-06 — Fix: hand-closed MT5 positions stayed open in Terminal (production)
- autotrade._closed → journal_manual(): EA close reason manual / so → journal trade closed (outcome=manual, result_r=broker R, broker_close) or BO trade.status=manual; Telegram note. sync_broker_closes() catch-up runs in the 15-min scan per tenant (fixes old stuck trades after publish). Test: backend/tests/manual_mt5_hand_close.py.

## Pending (user-approved 2026-06)
- Вкладка «Инструменты брокера»: MT5 / Bybit / Testnet — чтение списков, авто-сверка с ценой (<5% → переименовать и пересчитать сигнал), ручная правка, библиотека готовых сопоставлений по брокеру, повтор отправки пока цена в пределах; сверка при подключении и ежедневно 06:00 МСК (cron).
- Баланс MT5 + % роста; три баланса: 1) с ручным вмешательством 2) без вмешательства (ручные закрытия → авто-исход) 3) полный автомат (с пропущенными по риску/отменёнными).
- «Результаты»: отдельный анализ торговли MT5 и ручных закрытий + советы по истории.

## 2026-06 — Результаты → «MT5 и ручные» (iter65)
- backend/mt5review.py, GET /api/results/mt5 (guests 403, 10-min cache, ?fresh): MT5 balance/equity/growth % (start = balance − closed profit), totals, by close reason, by pair/strategy/4h-MSK/weekday/direction, execution (entry slippage R, broker vs journal R, rejects), hand closes vs signal replay on H4 (SL/TP/BE, stored as trades.auto_shadow once resolved), signals skipped by limits with their journal R, advice ranked by gain (R and money, panic / greedy / good cuts / disable slices / stop-outs / limits / pair_busy→Разворот / rejects).
- UI: Showcase tab «MT5 и ручные» for logged-in users (components/showcase/Mt5Review.jsx, Mt5Parts.jsx). Seed for tests: backend/tests/seed_mt5review.py (--clean).
