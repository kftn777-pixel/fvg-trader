import { useCallback, useEffect, useState } from "react";
import { Download, OctagonX, Play } from "lucide-react";
import { PositionActions } from "@/components/autotrade/PositionActions";
import { EaConnect } from "@/components/autotrade/EaConnect";
import { BybitPanel, ConfirmBanner } from "@/components/autotrade/BybitPanel";
import { LiveGuard } from "@/components/autotrade/LiveGuard";
import { WatchdogPanel } from "@/components/autotrade/WatchdogPanel";
import { GridPanel } from "@/components/autotrade/GridPanel";
import { WTarget } from "@/components/autotrade/WTarget";
import { TunerPanel } from "@/components/autotrade/TunerPanel";
import { toast } from "sonner";
import { api, errMsg, fmtDate } from "@/lib/api";
import { Panel } from "@/components/Primitives";
import { Switch } from "@/components/ui/switch";

const API = process.env.REACT_APP_BACKEND_URL;
const ST = { queued: ["в очереди", "text-neutral-300"], confirm: ["ждёт подтверждения", "text-amber-300"], sent: ["отправлено в EA", "text-sky-300"], placed: ["лимитка в терминале", "text-sky-300"],
  filled: ["в позиции", "text-emerald-400"], closed: ["закрыта", "text-neutral-500"], rejected: ["отклонено EA", "text-red-400"],
  cancelled: ["отменено", "text-neutral-500"], skipped: ["пропущено", "text-amber-400"], synced: ["из другой установки", "text-neutral-600"] };
const ST_BYBIT = { sent: "отправлено в Bybit", placed: "лимитка на Bybit", rejected: "отклонено Bybit" };
const px = (x, d) => (x ? Number(x).toFixed(d ?? 5) : "—");
const levels = (o) => (o.bybit && o.b_sl
  ? { e: o.fill_price || o.b_entry, sl: o.b_sl, tp: o.b_tp, d: o.b_digits ?? o.digits }
  : { e: o.fill_price || o.entry, sl: o.sl, tp: o.tp, d: o.digits });
const Result = ({ o }) => (o.profit == null && o.r == null ? "—" : (
  <span className={(o.profit ?? o.r) > 0 ? "text-emerald-400" : (o.profit ?? o.r) < 0 ? "text-red-400" : "text-neutral-400"}>
    {o.profit != null ? `${o.profit > 0 ? "+" : ""}${o.profit.toFixed(2)}` : ""}{o.r != null ? ` · ${o.r > 0 ? "+" : ""}${o.r.toFixed(2)}R` : ""}
  </span>));
const SRC = { main: "Движок", bo: "Пробой W", test: "Тест" };

const Num = ({ label, value, step, onSave, testId, suffix }) => {
  const [v, setV] = useState(value);
  useEffect(() => setV(value), [value]);
  return (
    <label className="flex flex-col gap-1 text-xs text-neutral-500">{label}
      <div className="flex items-center gap-2">
        <input data-testid={testId} type="number" step={step} value={v} onChange={(e) => setV(e.target.value)} onBlur={async () => { if (Number(v) !== value && !(await onSave(Number(v)))) setV(value); }}
          className="w-24 h-9 bg-[#0e0e0e] border border-[#262626] px-2 font-mono text-sm text-white focus:border-[#3b82f6] outline-none" />
        <span className="text-neutral-500">{suffix}</span>
      </div>
    </label>
  );
};

const Toggle = ({ label, hint, checked, onChange, testId }) => (
  <label className="flex items-start gap-3 text-sm text-neutral-200">
    <Switch data-testid={testId} checked={checked} onCheckedChange={onChange} />
    <span>{label}{hint && <span className="block text-xs text-neutral-500 mt-0.5">{hint}</span>}</span>
  </label>
);

const Orders = ({ orders: all, partialOk, onDone }) => {
  const [showSkipped, setShowSkipped] = useState(false);
  const skipped = all.filter((o) => o.status === "skipped").length;
  const orders = showSkipped ? all : all.filter((o) => o.status !== "skipped");
  return (
  <div className="overflow-x-auto scroll-thin max-h-[32rem]">
    {skipped > 0 && <label className="flex items-center gap-2 text-xs text-neutral-400 mb-2 cursor-pointer" data-testid="at-show-skipped">
      <input type="checkbox" checked={showSkipped} onChange={(e) => setShowSkipped(e.target.checked)} data-testid="at-show-skipped-toggle" />
      Показать пропущенные ({skipped})
    </label>}
    <table className="w-full text-sm" data-testid="at-orders">
      <thead><tr className="text-[10px] uppercase tracking-wider text-neutral-500 text-left">
        {["Время", "Источник", "Инструмент", "Сторона", "Тип", "Вход", "SL", "TP", "Лот", "Итог", "Статус", ""].map((h) => <th key={h} className="pb-2 font-medium">{h}</th>)}
      </tr></thead>
      <tbody>{orders.map((o) => {
        const [l0, c] = ST[o.status] || [o.status, ""];
        const l = (o.bybit && ST_BYBIT[o.status]) || l0;
        const last = (o.events || [])[o.events.length - 1];
        const lv = levels(o);
        const scaled = o.bybit && o.ratio && o.ratio !== 1;
        return (
          <tr key={o.id} className="border-t border-[#1a1a1a]" data-testid={`at-order-${o.oid || o.id}`}>
            <td className="py-1.5 font-mono text-xs">{fmtDate(o.created_at)}</td>
            <td className="text-xs">{SRC[o.source] || o.source}{o.via === "auto" ? " · авто" : o.via === "manual" ? " · «Вошёл»" : ""}</td>
            <td className="font-mono text-xs" data-testid={`at-symbol-${o.oid || o.id}`}>{o.bybit_symbol || o.symbol}
              {o.bybit_symbol && o.bybit_symbol !== o.symbol && <span className="block text-[10px] text-neutral-500">{o.symbol}{scaled ? ` ×${o.ratio}` : ""}</span>}</td>
            <td className={`text-xs ${o.direction === "long" ? "text-emerald-400" : "text-red-400"}`}>{o.direction ? o.direction.toUpperCase() : "—"}</td>
            <td className="text-xs">{o.type === "limit" ? "лимит" : o.type ? "рынок" : "—"}</td>
            <td className="font-mono text-xs" title={scaled ? `в приложении: вход ${px(o.entry, o.digits)} · SL ${px(o.sl, o.digits)} · TP ${px(o.tp, o.digits)}` : undefined}>{px(lv.e, lv.d)}</td>
            <td className="font-mono text-xs">{px(lv.sl, lv.d)}</td><td className="font-mono text-xs">{px(lv.tp, lv.d)}</td>
            <td className="font-mono text-xs">{o.lots || "—"}</td>
            <td className="font-mono text-xs" data-testid={`at-result-${o.oid || o.id}`}><Result o={o} /></td>
            <td className={`text-xs ${c}`} title={last?.note}>{l}{last?.note && last.note !== o.status ? <span className="block text-[10px] text-neutral-500">{last.note}</span> : null}</td>
            <td>{["queued", "confirm", "sent", "placed", "filled"].includes(o.status) && <PositionActions o={o} partialOk={partialOk} onDone={onDone} compact={o.status !== "filled" || o.bybit} />}</td>
          </tr>
        );
      })}</tbody>
    </table>
    {!orders.length && <div className="text-sm text-neutral-500 py-4" data-testid="at-orders-empty">Ордеров пока нет.</div>}
  </div>
  );
};

export default function Autotrade() {
  const [d, setD] = useState(null);
  const [testSym, setTestSym] = useState("EURUSD");
  const load = useCallback(() => api.get("/autotrade/state").then((r) => setD(r.data)), []);
  useEffect(() => { load(); const id = setInterval(load, 5000); return () => clearInterval(id); }, [load]);
  const save = async (patch, msg) => { try { await api.put("/autotrade/config", patch); if (msg) toast(msg); await load(); return true; } catch (e) { toast.error(errMsg(e)); return false; } };
  const act = async (fn, msg) => { try { await fn(); if (msg) toast(msg); await load(); } catch (e) { toast.error(errMsg(e)); } };
  const cancel = (oid) => act(() => api.post(`/autotrade/cancel/${oid}`), d?.config.executor === "bybit" ? "Команда закрыть отправлена в Bybit" : "Команда снять отправлена в EA — пункт 4 загорится после ответа советника");
  if (!d) return null;
  const c = d.config;
  const bb = c.executor === "bybit";
  const dst = bb ? "Bybit" : "MT5";
  return (
    <div className="space-y-6" data-testid="autotrade-page">
      <div className="flex items-end justify-between flex-wrap gap-4">
        <div>
          <h1 className="font-display font-bold tracking-tight text-3xl sm:text-4xl lg:text-5xl">Автоторговля</h1>
          <p className="text-neutral-500 text-sm mt-2 max-w-3xl" data-testid="at-subtitle">{bb
            ? "Исполнение через API Bybit: сервер приложения раз в 15 с ставит ордера на фьючерсы TradFi (USDT) с нашими SL/TP, считает объём по риску, переносит стоп в безубыток и снимает/закрывает сделку, когда её отменяет приложение. Демо или реальный счёт — переключатель в блоке подключения; первый реальный ордер ждёт вашего подтверждения."
            : "Мост MT5 для любого брокера (в т.ч. Bybit MT5): советник FVG_MT5_Bridge в вашем терминале раз в несколько секунд забирает сигналы, открывает сделку с нашими SL/TP, считает лот по риску, переносит стоп в безубыток и снимает/закрывает сделку, когда её отменяет приложение. Он же передаёт список символов брокера и свечи (источник «MetaTrader 5» в настройках). Сначала проверьте на демо-счёте."}</p>
        </div>
        {c.halted
          ? <button data-testid="at-resume-button" onClick={() => act(() => api.post("/autotrade/halt", { on: false }), "Торговля возобновлена")} className="flex items-center gap-2 h-10 px-4 border border-emerald-500/60 text-emerald-300 hover:bg-emerald-500/10"><Play className="w-4 h-4" />Возобновить</button>
          : <button data-testid="at-halt-button" onClick={() => act(() => api.post("/autotrade/halt", { on: true }), bb ? "Стоп всё: очередь очищена, сервер закроет все позиции и снимет ордера на Bybit" : "Стоп всё: очередь очищена, EA закроет все позиции и снимет ордера")} className="flex items-center gap-2 h-10 px-4 bg-red-600 hover:bg-red-500 text-white font-semibold"><OctagonX className="w-4 h-4" />Стоп всё</button>}
      </div>
      <ConfirmBanner orders={d.orders} reload={load} />
      <TunerPanel />
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="border border-[#262626] p-4" data-testid="at-summary">
          <div className="text-[11px] uppercase tracking-[0.12em] text-neutral-500 mb-1">Сейчас</div>
          <div className="font-display text-xl font-bold">{c.halted ? <span className="text-red-400">остановлено</span> : c.enabled ? (c.full_auto ? "полный автомат" : "полуавтомат") : <span className="text-neutral-400">выключено</span>}</div>
          <div className="font-mono text-xs text-neutral-500 mt-1">активных ордеров {d.open} из {c.max_open} · риск {c.risk_pct}% · дневной стоп {c.daily_loss_pct}%</div>
          <div className="flex gap-1 mt-3" data-testid="at-executor">
            {[["mt5", "MT5 (советник)"], ["bybit", "API Bybit"]].map(([k, l]) => (
              <button key={k} data-testid={`at-exec-${k}`} onClick={() => k !== c.executor && save({ executor: k }, `Исполнение: ${l}`)}
                className={`h-8 px-3 text-xs border transition-colors ${c.executor === k ? "border-[#3b82f6] bg-[#3b82f6]/15 text-sky-200" : "border-[#262626] text-neutral-400 hover:border-neutral-500"}`}>{l}</button>
            ))}
          </div>
        </div>
        {c.executor === "bybit" ? (
          <div className="border border-[#262626] p-4 text-xs text-neutral-400" data-testid="at-bybit-note">
            <div className="text-[11px] uppercase tracking-[0.12em] text-neutral-500 mb-2">Исполнение через API Bybit</div>
            Ордера ставит сервер приложения через ваш прокси — терминал и включённый компьютер не нужны. Советник MT5, если он запущен, новых ордеров не получает. Лимиты, «Стоп всё» и дневная сводка общие.
          </div>
        ) : (
        <div className="border border-[#262626] p-4">
          <div className="text-[11px] uppercase tracking-[0.12em] text-neutral-500 mb-2">Советник для MT5</div>
          <a data-testid="at-download-ea" href={`${API}/api/autotrade/ea.mq5?url=${encodeURIComponent(API)}`} className="inline-flex items-center gap-2 h-9 px-3 text-sm border border-[#3b82f6]/60 text-sky-300 hover:border-sky-400"><Download className="w-4 h-4" />Скачать FVG_MT5_Bridge.mq5</a>
          <div className="text-xs text-neutral-500 mt-2">Версия 6: любой брокер, список символов, свечи, свопы и комиссия за лот для бэктеста, точная маржа для защиты от Margin Call, частичное закрытие сеткой — если советник стоял раньше, скачайте и скомпилируйте заново. Адрес и ключ уже вписаны. <button data-testid="at-new-token" className="underline hover:text-white" onClick={() => act(() => api.post("/autotrade/token"), "Новый ключ создан — скачайте EA заново")}>Сменить ключ</button></div>
        </div>
        )}
      </div>
      {c.executor === "bybit"
        ? <BybitPanel d={d} testSym={testSym} setTestSym={setTestSym} reload={load} onCancel={cancel} onEnable={() => save({ enabled: true }, "Полуавтомат включён")}
            onTest={() => act(() => api.post("/autotrade/test", { symbol: testSym }), "Тестовая лимитка BUY на 3% ниже цены поставлена в очередь — Bybit получит её в течение 15 с")} />
        : <EaConnect d={d} testSym={testSym} setTestSym={setTestSym} onCancel={cancel} onEnable={() => save({ enabled: true }, "Полуавтомат включён")}
            onTest={() => act(() => api.post("/autotrade/test", { symbol: testSym }), "Тестовая лимитка BUY на 3% ниже цены поставлена в очередь")} />}
      <Panel title="Режим и защита" testId="at-config">
        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
          <div className="space-y-4">
            <Toggle testId="at-enabled-switch" label="Автоторговля включена" checked={c.enabled} onChange={(v) => save({ enabled: v }, v ? "Автоторговля включена" : "Автоторговля выключена")}
              hint={`Полуавтомат: ордер уходит в ${dst}, когда вы нажимаете «Вошёл»/«Взял» в Telegram или в приложении.`} />
            <Toggle testId="at-full-auto-switch" label="Полный автомат" checked={c.full_auto} onChange={(v) => save({ full_auto: v }, v ? `Полный автомат: каждый новый сигнал уходит в ${dst}` : "Полуавтомат")}
              hint="Каждый новый сигнал, прошедший фильтры приложения, исполняется без нажатия." />
            <Toggle testId="at-src-main" label="Сигналы основного движка" checked={!!c.sources.main} onChange={(v) => save({ sources: { ...c.sources, main: v } })} hint="Лимит/рынок как в приложении, перенос в безубыток по правилу движка." />
            <Toggle testId="at-src-bo" label="Сигналы пробоев W-фрактала" checked={!!c.sources.bo} onChange={(v) => save({ sources: { ...c.sources, bo: v } })} hint="Вход по первому H4 FVG после пробоя (и после выхода из D FVG, если правило включено)." />
            <Toggle testId="at-one-per-pair-switch" label="Одна сделка на пару" checked={c.one_per_pair !== false} onChange={(v) => save({ one_per_pair: v }, v ? "Одна сделка на пару: включено" : "Одна сделка на пару: выключено")}
              hint={`Новый ордер по паре не уходит в ${dst}, пока по ней есть ордер в очереди, ожидающий подтверждения, лимитка или открытая позиция. Сигналы и Telegram — как раньше.`} />
            {c.one_per_pair !== false && (
              <div className="ml-12 flex flex-wrap gap-2" data-testid="at-pair-mode">
                {[["block", "Блокировать вторую сделку"], ["reverse", "Разворот: противоположный сигнал закрывает текущую"]].map(([v, l]) => (
                  <button key={v} data-testid={`at-pair-mode-${v}`} onClick={() => save({ pair_mode: v }, v === "reverse" ? "Режим «Разворот»: противоположный сигнал закроет сделку и откроет новую" : "Вторая сделка по паре блокируется")}
                    className={`h-8 px-3 text-xs border transition-colors ${(c.pair_mode || "block") === v ? "border-[#3b82f6] text-white bg-[#3b82f6]/10" : "border-[#262626] text-neutral-400 hover:text-white"}`}>{l}</button>
                ))}
                <p className="w-full text-xs text-neutral-500">{(c.pair_mode || "block") === "reverse"
                  ? "Сигнал в ту же сторону — пропуск. Противоположный — прежняя сделка закрывается (лимитка снимается), новая уходит после закрытия (до 15 мин), безопасно и для неттинговых счетов."
                  : "Любой второй сигнал по паре — пропуск с сообщением в Telegram."}</p>
              </div>
            )}
            <GridPanel />
            <WTarget />
            <Toggle testId="at-skip-alerts-switch" label="Сообщать о неотправленных ордерах" checked={c.skip_alerts !== false} onChange={(v) => save({ skip_alerts: v }, v ? "Сообщения о пропусках включены" : "Сообщения о пропусках выключены")}
              hint="Ответом на сигнал в Telegram: почему ордер не ушёл (пара занята, нет у брокера, лимит сделок…) и о развороте." />
            {!bb && <Toggle testId="at-broker-only-switch" label="Только символы брокера" checked={!!c.broker_only} onChange={(v) => save({ broker_only: v }, v ? "Сигналы по инструментам, которых нет у брокера, будут пропускаться" : "Ограничение по брокеру снято")}
              hint={d.broker_symbols ? `Сигнал по инструменту, которого нет у брокера (список: ${d.broker_symbols} символов от советника), не уходит в MT5 и пишется как пропуск.` : "Список символов брокера ещё не получен — нужен советник v3 на связи."} />}
            <Toggle testId="at-alerts-switch" label="Предупреждения в Telegram" checked={c.alerts !== false} onChange={(v) => save({ alerts: v }, v ? "Предупреждения включены" : "Предупреждения выключены")}
              hint={`Дневной стоп, нет связи с ${bb ? "API Bybit" : "советником MT5"} больше 5 минут и «связь восстановлена» — по одному сообщению на случай.`} />
            <div className="flex items-start gap-3">
              <Toggle testId="at-daily-switch" label="Дневная сводка в Telegram" checked={c.daily_summary !== false} onChange={(v) => save({ daily_summary: v }, v ? "Сводка автоторговли включена" : "Сводка автоторговли выключена")}
                hint="Отдельным сообщением вместе с дневным отчётом (Пн–Пт 21:00 МСК): ордера, итог в деньгах и R, баланс, открытые позиции, пропуски и ошибки." />
              <button data-testid="at-daily-send" onClick={() => act(() => api.post("/autotrade/daily/send"), "Сводка отправлена в Telegram")} className="shrink-0 h-8 px-2 text-xs border border-[#262626] hover:border-neutral-500 text-neutral-300">Отправить сейчас</button>
            </div>
          </div>
          <div className="space-y-4">
            <div className="flex flex-wrap gap-6">
              <Num testId="at-risk" label="Риск на сделку" value={c.risk_pct} step="0.1" suffix="% баланса" onSave={(v) => save({ risk_pct: v }, "Риск сохранён")} />
              <Num testId="at-max-open" label="Макс. открытых" value={c.max_open} step="1" suffix="сделок" onSave={(v) => save({ max_open: v }, "Лимит сохранён")} />
              <Num testId="at-daily-loss" label="Дневной стоп" value={c.daily_loss_pct} step="0.5" suffix="% от баланса на начало дня" onSave={(v) => save({ daily_loss_pct: v }, "Дневной стоп сохранён")} />
            </div>
            {!bb && <>
            {d.broker_symbols > 0 && <p data-testid="at-broker-autosym" className="text-xs text-emerald-300/80">Символы подбираются автоматически по списку брокера ({d.broker_symbols}): EURUSD → EURUSD.m, US500 → US500.cash, XAUUSD → GOLD… Суффикс нужен, только если подбор не нашёл символ.</p>}
            <label className="flex flex-col gap-1 text-xs text-neutral-500">Суффикс символов в MT5 (если есть, напр. «.s»)
              <input data-testid="at-suffix" defaultValue={c.suffix} onBlur={(e) => e.target.value !== c.suffix && save({ suffix: e.target.value.trim() }, "Суффикс сохранён")}
                className="w-40 h-9 bg-[#0e0e0e] border border-[#262626] px-2 font-mono text-sm text-white focus:border-[#3b82f6] outline-none" />
            </label>
            <label className="flex flex-col gap-1 text-xs text-neutral-500">Свои названия символов (одна строка = «как в приложении=как в MT5», напр. NGAS=NATGAS)
              <textarea data-testid="at-symbol-map" rows={3} defaultValue={Object.entries(c.symbol_map).map(([a, b]) => `${a}=${b}`).join("\n")}
                onBlur={(e) => save({ symbol_map: Object.fromEntries(e.target.value.split("\n").map((l) => l.split("=").map((x) => x.trim())).filter((p) => p.length === 2 && p[0] && p[1])) }, "Названия сохранены")}
                className="bg-[#0e0e0e] border border-[#262626] p-2 font-mono text-xs text-white focus:border-[#3b82f6] outline-none" />
            </label>
            </>}
            {bb && <p className="text-xs text-neutral-500" data-testid="at-bybit-symbols-note">Символы Bybit подбираются автоматически: форекс и акции — «тикер+USDT», металлы и нефть — XAUUSDT, CLUSDT…, индексы — через ETF (US500 → SPYUSDT). Дневной стоп считается сервером от баланса на 00:00 МСК.</p>}
          </div>
        </div>
      </Panel>
      <LiveGuard />
      <WatchdogPanel />
      {!bb && <Panel title="Как подключить" testId="at-howto">
        <ol className="text-sm text-neutral-400 space-y-1 list-decimal pl-5 max-w-4xl">
          <li>Откройте демо-счёт у любого MT5-брокера (например, Bybit MT5 TradFi) и войдите в терминал MT5 на ПК или VPS — он должен работать постоянно. Скачивайте советник в рабочей (опубликованной) версии приложения: preview засыпает, и советник теряет связь.</li>
          <li>Сервис → Настройки → Советники: включите «Разрешить алгоритмическую торговлю» и «Разрешить WebRequest», добавьте адрес <code className="text-sky-300">{API}</code>.</li>
          <li>Скачайте советник, положите в MQL5/Experts, откройте в MetaEditor и нажмите «Компилировать».</li>
          <li>Перетащите FVG_MT5_Bridge на любой график. Статус выше станет «на связи».</li>
          <li>Нажмите «Тестовый ордер» — в терминале появится лимитка BUY на 3% ниже цены; снимите её кнопкой «Снять из приложения» в пункте 4 или крестиком ✕ в таблице «Ордера» ниже (не в самом MT5). Когда все шаги чек-листа зелёные, включайте полуавтомат.</li>
        </ol>
      </Panel>}
      <Panel title={`Ордера · ${d.orders.filter((o) => o.status !== "skipped").length}`} testId="at-orders-panel"><Orders orders={d.orders} partialOk={!bb && Number(d.ea?.ver || 0) >= 8} onDone={load} /></Panel>
    </div>
  );
}
