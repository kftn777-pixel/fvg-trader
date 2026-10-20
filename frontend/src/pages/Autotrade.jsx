import { useCallback, useEffect, useState } from "react";
import { Download, OctagonX, Play, Send, X } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg, fmtDate } from "@/lib/api";
import { Panel } from "@/components/Primitives";
import { Switch } from "@/components/ui/switch";

const API = process.env.REACT_APP_BACKEND_URL;
const ST = { queued: ["в очереди", "text-neutral-300"], sent: ["отправлено в EA", "text-sky-300"], placed: ["лимитка в терминале", "text-sky-300"],
  filled: ["в позиции", "text-emerald-400"], closed: ["закрыта", "text-neutral-500"], rejected: ["отклонено EA", "text-red-400"],
  cancelled: ["отменено", "text-neutral-500"], skipped: ["пропущено", "text-amber-400"] };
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

const EaStatus = ({ ea }) => (
  <div data-testid="at-ea-status" className={`border p-4 ${ea.online ? "border-emerald-500/50 bg-emerald-500/5" : "border-[#262626]"}`}>
    <div className="text-[11px] uppercase tracking-[0.12em] text-neutral-500 mb-1">EA в терминале Bybit MT5</div>
    <div className={`font-display text-xl font-bold ${ea.online ? "text-emerald-400" : "text-neutral-400"}`}>{ea.online ? "на связи" : "не подключён"}</div>
    <div className="font-mono text-xs text-neutral-500 mt-1">
      {ea.at ? `счёт ${ea.account || "—"} · баланс ${ea.balance} · средства ${ea.equity} · последний опрос ${fmtDate(ea.at)}` : "EA ещё ни разу не выходил на связь"}
      {ea.dd_halt && <span className="text-red-400"> · дневной лимит убытка достигнут — новые входы заблокированы</span>}
    </div>
  </div>
);

const Orders = ({ orders: all, onCancel }) => {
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
        {["Время", "Источник", "Инструмент MT5", "Сторона", "Тип", "Вход", "SL", "TP", "Лот", "Статус", ""].map((h) => <th key={h} className="pb-2 font-medium">{h}</th>)}
      </tr></thead>
      <tbody>{orders.map((o) => {
        const [l, c] = ST[o.status] || [o.status, ""];
        const last = (o.events || [])[o.events.length - 1];
        return (
          <tr key={o.id} className="border-t border-[#1a1a1a]" data-testid={`at-order-${o.oid || o.id}`}>
            <td className="py-1.5 font-mono text-xs">{fmtDate(o.created_at)}</td>
            <td className="text-xs">{SRC[o.source] || o.source}{o.via === "auto" ? " · авто" : o.via === "manual" ? " · «Вошёл»" : ""}</td>
            <td className="font-mono text-xs">{o.symbol}</td>
            <td className={`text-xs ${o.direction === "long" ? "text-emerald-400" : "text-red-400"}`}>{o.direction ? o.direction.toUpperCase() : "—"}</td>
            <td className="text-xs">{o.type === "limit" ? "лимит" : o.type ? "рынок" : "—"}</td>
            <td className="font-mono text-xs">{o.entry ?? "—"}</td><td className="font-mono text-xs">{o.sl ?? "—"}</td><td className="font-mono text-xs">{o.tp ?? "—"}</td>
            <td className="font-mono text-xs">{o.lots || "—"}</td>
            <td className={`text-xs ${c}`} title={last?.note}>{l}{last?.note && last.note !== o.status ? <span className="block text-[10px] text-neutral-500">{last.note}</span> : null}</td>
            <td>{["sent", "placed", "filled"].includes(o.status) && <button data-testid={`at-close-${o.oid}`} onClick={() => onCancel(o.oid)} className="text-neutral-500 hover:text-red-400" title="Закрыть / снять"><X className="w-4 h-4" /></button>}</td>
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
  if (!d) return null;
  const c = d.config;
  return (
    <div className="space-y-6" data-testid="autotrade-page">
      <div className="flex items-end justify-between flex-wrap gap-4">
        <div>
          <h1 className="font-display font-bold tracking-tight text-3xl sm:text-4xl lg:text-5xl">Автоторговля</h1>
          <p className="text-neutral-500 text-sm mt-2 max-w-3xl">Мост в Bybit MT5: советник FVG_Bybit_Bridge в вашем терминале раз в несколько секунд забирает сигналы, открывает сделку с нашими SL/TP, считает лот по риску, переносит стоп в безубыток и снимает/закрывает сделку, когда её отменяет приложение. Сначала проверьте на демо-счёте.</p>
        </div>
        {c.halted
          ? <button data-testid="at-resume-button" onClick={() => act(() => api.post("/autotrade/halt", { on: false }), "Торговля возобновлена")} className="flex items-center gap-2 h-10 px-4 border border-emerald-500/60 text-emerald-300 hover:bg-emerald-500/10"><Play className="w-4 h-4" />Возобновить</button>
          : <button data-testid="at-halt-button" onClick={() => act(() => api.post("/autotrade/halt", { on: true }), "Стоп всё: очередь очищена, EA закроет все позиции и снимет ордера")} className="flex items-center gap-2 h-10 px-4 bg-red-600 hover:bg-red-500 text-white font-semibold"><OctagonX className="w-4 h-4" />Стоп всё</button>}
      </div>
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <EaStatus ea={d.ea} />
        <div className="border border-[#262626] p-4" data-testid="at-summary">
          <div className="text-[11px] uppercase tracking-[0.12em] text-neutral-500 mb-1">Сейчас</div>
          <div className="font-display text-xl font-bold">{c.halted ? <span className="text-red-400">остановлено</span> : c.enabled ? (c.full_auto ? "полный автомат" : "полуавтомат") : <span className="text-neutral-400">выключено</span>}</div>
          <div className="font-mono text-xs text-neutral-500 mt-1">активных ордеров {d.open} из {c.max_open} · риск {c.risk_pct}% · дневной стоп {c.daily_loss_pct}%</div>
        </div>
        <div className="border border-[#262626] p-4">
          <div className="text-[11px] uppercase tracking-[0.12em] text-neutral-500 mb-2">Советник для MT5</div>
          <a data-testid="at-download-ea" href={`${API}/api/autotrade/ea.mq5?url=${encodeURIComponent(API)}`} className="inline-flex items-center gap-2 h-9 px-3 text-sm border border-[#3b82f6]/60 text-sky-300 hover:border-sky-400"><Download className="w-4 h-4" />Скачать FVG_Bybit_Bridge.mq5</a>
          <div className="text-xs text-neutral-500 mt-2">Адрес и ключ уже вписаны. <button data-testid="at-new-token" className="underline hover:text-white" onClick={() => act(() => api.post("/autotrade/token"), "Новый ключ создан — скачайте EA заново")}>Сменить ключ</button></div>
        </div>
      </div>
      <Panel title="Режим и защита" testId="at-config">
        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
          <div className="space-y-4">
            <Toggle testId="at-enabled-switch" label="Автоторговля включена" checked={c.enabled} onChange={(v) => save({ enabled: v }, v ? "Автоторговля включена" : "Автоторговля выключена")}
              hint="Полуавтомат: ордер уходит в MT5, когда вы нажимаете «Вошёл»/«Взял» в Telegram или в приложении." />
            <Toggle testId="at-full-auto-switch" label="Полный автомат" checked={c.full_auto} onChange={(v) => save({ full_auto: v }, v ? "Полный автомат: каждый новый сигнал уходит в MT5" : "Полуавтомат")}
              hint="Каждый новый сигнал, прошедший фильтры приложения, исполняется без нажатия." />
            <Toggle testId="at-src-main" label="Сигналы основного движка" checked={!!c.sources.main} onChange={(v) => save({ sources: { ...c.sources, main: v } })} hint="Лимит/рынок как в приложении, перенос в безубыток по правилу движка." />
            <Toggle testId="at-src-bo" label="Сигналы пробоев W-фрактала" checked={!!c.sources.bo} onChange={(v) => save({ sources: { ...c.sources, bo: v } })} hint="Вход по первому H4 FVG после пробоя (и после выхода из D FVG, если правило включено)." />
          </div>
          <div className="space-y-4">
            <div className="flex flex-wrap gap-6">
              <Num testId="at-risk" label="Риск на сделку" value={c.risk_pct} step="0.1" suffix="% баланса" onSave={(v) => save({ risk_pct: v }, "Риск сохранён")} />
              <Num testId="at-max-open" label="Макс. открытых" value={c.max_open} step="1" suffix="сделок" onSave={(v) => save({ max_open: v }, "Лимит сохранён")} />
              <Num testId="at-daily-loss" label="Дневной стоп" value={c.daily_loss_pct} step="0.5" suffix="% от баланса на начало дня" onSave={(v) => save({ daily_loss_pct: v }, "Дневной стоп сохранён")} />
            </div>
            <label className="flex flex-col gap-1 text-xs text-neutral-500">Суффикс символов в Bybit MT5 (если есть, напр. «.s»)
              <input data-testid="at-suffix" defaultValue={c.suffix} onBlur={(e) => e.target.value !== c.suffix && save({ suffix: e.target.value.trim() }, "Суффикс сохранён")}
                className="w-40 h-9 bg-[#0e0e0e] border border-[#262626] px-2 font-mono text-sm text-white focus:border-[#3b82f6] outline-none" />
            </label>
            <label className="flex flex-col gap-1 text-xs text-neutral-500">Свои названия символов (одна строка = «как в приложении=как в MT5», напр. NGAS=NATGAS)
              <textarea data-testid="at-symbol-map" rows={3} defaultValue={Object.entries(c.symbol_map).map(([a, b]) => `${a}=${b}`).join("\n")}
                onBlur={(e) => save({ symbol_map: Object.fromEntries(e.target.value.split("\n").map((l) => l.split("=").map((x) => x.trim())).filter((p) => p.length === 2 && p[0] && p[1])) }, "Названия сохранены")}
                className="bg-[#0e0e0e] border border-[#262626] p-2 font-mono text-xs text-white focus:border-[#3b82f6] outline-none" />
            </label>
            <div className="flex items-end gap-2">
              <label className="flex flex-col gap-1 text-xs text-neutral-500">Проверка на демо
                <input data-testid="at-test-symbol" value={testSym} onChange={(e) => setTestSym(e.target.value.toUpperCase())} className="w-32 h-9 bg-[#0e0e0e] border border-[#262626] px-2 font-mono text-sm text-white outline-none" />
              </label>
              <button data-testid="at-test-button" onClick={() => act(() => api.post("/autotrade/test", { symbol: testSym }), "Тестовая лимитка BUY на 3% ниже цены поставлена в очередь")} className="flex items-center gap-2 h-9 px-3 text-sm border border-[#262626] hover:border-neutral-500"><Send className="w-4 h-4" />Тестовый ордер</button>
            </div>
          </div>
        </div>
      </Panel>
      <Panel title="Как подключить" testId="at-howto">
        <ol className="text-sm text-neutral-400 space-y-1 list-decimal pl-5 max-w-4xl">
          <li>Откройте демо-счёт Bybit MT5 (TradFi) и войдите в терминал MT5 на ПК или VPS — он должен работать постоянно.</li>
          <li>Сервис → Настройки → Советники: включите «Разрешить алгоритмическую торговлю» и «Разрешить WebRequest», добавьте адрес <code className="text-sky-300">{API}</code>.</li>
          <li>Скачайте советник, положите в MQL5/Experts, откройте в MetaEditor и нажмите «Компилировать».</li>
          <li>Перетащите FVG_Bybit_Bridge на любой график. Статус выше станет «на связи».</li>
          <li>Нажмите «Тестовый ордер» — в терминале появится лимитка BUY на 3% ниже цены; снимите её крестиком в таблице. Затем включайте полуавтомат.</li>
        </ol>
      </Panel>
      <Panel title={`Ордера · ${d.orders.length}`} testId="at-orders-panel"><Orders orders={d.orders} onCancel={(oid) => act(() => api.post(`/autotrade/cancel/${oid}`), "Команда закрыть отправлена в EA")} /></Panel>
    </div>
  );
}
