import { useCallback, useEffect, useState } from "react";
import { PlugZap, Save, X } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg, fmtDate } from "@/lib/api";
import { Metric, Panel, RValue } from "@/components/Primitives";

const MODES = [["off", "Выключено"], ["main", "Только основная модель"], ["tester", "Только тестовые стратегии"], ["both", "Вместе"]];
const ST_RU = { queued: "в очереди", placed: "ордер выставлен", filled: "открыта", closed: "закрыта", cancelled: "отменена", rejected: "отклонена", skipped: "пропущена" };
const inp = "h-9 w-full bg-[#0a0a0a] border border-[#262626] px-3 text-sm outline-none focus:border-[#3b82f6]";

const Config = ({ cfg, strategies, onSaved }) => {
  const [f, setF] = useState({ ...cfg, key: "", secret: "", proxy: "" });
  useEffect(() => { setF({ ...cfg, key: "", secret: "", proxy: "" }); }, [cfg]);
  const save = async () => {
    try { await api.put("/testnet/config", f); toast("Сохранено"); onSaved(); } catch (e) { toast.error(errMsg(e)); }
  };
  const check = async () => {
    const r = await api.post("/testnet/check");
    r.data.ok ? toast(`Связь есть · баланс ${r.data.equity?.toFixed(2)} USDT · ${r.data.instruments} инструментов`) : toast.error(r.data.error || "нет связи");
  };
  const flipS = (id) => setF((x) => ({ ...x, strategies: x.strategies.includes(id) ? x.strategies.filter((y) => y !== id) : [...x.strategies, id] }));
  return (
    <Panel title="Подключение Bybit testnet" testId="tn-config">
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
        <label className="text-xs text-neutral-400">Счёт
          <select data-testid="tn-env" value={f.env} onChange={(e) => setF({ ...f, env: e.target.value })} className={`${inp} mt-1`}>
            <option value="testnet">Bybit Testnet (testnet.bybit.com)</option><option value="demo">Bybit Demo Trading (TradFi-пары)</option></select></label>
        <label className="text-xs text-neutral-400">Плечо
          <input data-testid="tn-leverage" type="number" min={1} max={50} value={f.leverage} onChange={(e) => setF({ ...f, leverage: Number(e.target.value) })} className={`${inp} mt-1`} /></label>
        <label className="text-xs text-neutral-400">API-ключ {cfg.key && <span className="text-neutral-600">сохранён {cfg.key}</span>}
          <input data-testid="tn-key" value={f.key} onChange={(e) => setF({ ...f, key: e.target.value })} placeholder="вставьте, чтобы заменить" className={`${inp} mt-1 font-mono`} /></label>
        <label className="text-xs text-neutral-400">Секрет {cfg.has_secret && <span className="text-neutral-600">сохранён</span>}
          <input data-testid="tn-secret" type="password" value={f.secret} onChange={(e) => setF({ ...f, secret: e.target.value })} placeholder="вставьте, чтобы заменить" className={`${inp} mt-1 font-mono`} /></label>
        <label className="text-xs text-neutral-400 md:col-span-2">Прокси (пусто — как у основного Bybit: {cfg.proxy || "не задан"})
          <input data-testid="tn-proxy" value={f.proxy} onChange={(e) => setF({ ...f, proxy: e.target.value })} placeholder="http://user:pass@host:port" className={`${inp} mt-1 font-mono`} /></label>
      </div>
      <div className="mt-4 text-xs text-neutral-400">Какие сигналы отправлять</div>
      <div className="flex flex-wrap gap-1.5 mt-1" data-testid="tn-mode">{MODES.map(([k, l]) => (
        <button key={k} data-testid={`tn-mode-${k}`} onClick={() => setF({ ...f, mode: k })}
          className={`px-3 h-8 text-xs border transition-colors duration-150 ${f.mode === k ? "border-[#3b82f6] bg-[#3b82f6]/15 text-white" : "border-[#262626] text-neutral-400 hover:text-white"}`}>{l}</button>))}</div>
      {(f.mode === "tester" || f.mode === "both") && (
        <div className="mt-3"><div className="text-xs text-neutral-400 mb-1">Тестовые стратегии в тестнете (пары — из их последнего теста)</div>
          <div className="flex flex-wrap gap-1.5">{strategies.filter((s) => s.spec).map((s) => (
            <button key={s.id} data-testid={`tn-strategy-${s.id}`} onClick={() => flipS(s.id)}
              className={`px-2 h-7 text-xs border transition-colors duration-150 ${f.strategies.includes(s.id) ? "border-emerald-500/60 bg-emerald-500/10 text-white" : "border-[#262626] text-neutral-400"}`}>{s.name}</button>))}
            {!strategies.some((s) => s.spec) && <span className="text-xs text-neutral-600">сначала соберите стратегию во вкладке «Стратегии»</span>}</div></div>)}
      <div className="flex flex-wrap gap-2 mt-4">
        <button data-testid="tn-save" onClick={save} className="h-9 px-4 flex items-center gap-2 bg-[#3b82f6] text-white text-sm hover:bg-[#2563eb] transition-colors duration-150"><Save className="w-4 h-4" />Сохранить</button>
        <button data-testid="tn-check" onClick={check} className="h-9 px-4 flex items-center gap-2 border border-[#262626] text-sm hover:border-neutral-500 transition-colors duration-150"><PlugZap className="w-4 h-4" />Проверить связь</button>
      </div>
      <p className="text-[11px] text-neutral-600 mt-3">Ключ создаётся на testnet.bybit.com → API (права: торговля контрактами). Размер — тот же риск % из «Автоторговли» от баланса тестнета; стоп и тейк ставятся на бирже.
        По одному символу — одна сделка. Ключи укажите только в одном окружении (сайт или превью), иначе сигналы задвоятся.</p>
    </Panel>
  );
};

const Orders = ({ orders, reload }) => {
  const close = async (id) => { try { await api.post(`/testnet/orders/${id}/close`); toast("Закрываю…"); reload(); } catch (e) { toast.error(errMsg(e)); } };
  return (
    <Panel title="Сделки в тестнете" testId="tn-orders">
      {!orders.length ? <div className="text-sm text-neutral-500">Сделок пока нет.</div> : (
        <div className="overflow-x-auto scroll-thin"><table className="w-full text-xs">
          <thead><tr className="text-neutral-500 text-left border-b border-[#262626]">{["Время", "Источник", "Символ", "Сторона", "Вход", "Стоп", "Тейк", "Статус", "PnL", "R", ""].map((h) => <th key={h} className="px-2 py-1.5 font-normal">{h}</th>)}</tr></thead>
          <tbody>{orders.map((o, i) => (
            <tr key={o.id} data-testid={`tn-order-${i}`} className="border-b border-[#1a1a1a]" title={(o.events || []).map((e) => `${fmtDate(e.at)} ${e.note}`).join("\n")}>
              <td className="px-2 py-1.5 font-mono">{fmtDate(o.created_at)}</td><td className="px-2">{o.source === "main" ? `движок · ${o.strategy}` : `тест · ${o.strategy}`}</td>
              <td className="px-2 font-mono">{o.symbol || o.app_symbol}</td><td className={`px-2 ${o.direction === "long" ? "text-emerald-400" : "text-red-400"}`}>{o.direction === "long" ? "лонг" : "шорт"}</td>
              <td className="px-2 font-mono">{o.fill || o.entry}</td><td className="px-2 font-mono">{o.sl}</td><td className="px-2 font-mono">{o.tp ?? "—"}</td>
              <td className="px-2">{ST_RU[o.status] || o.status}{o.events?.length ? <span className="text-neutral-600"> · {o.events[o.events.length - 1].note}</span> : null}</td>
              <td className={`px-2 font-mono ${o.pnl > 0 ? "text-emerald-400" : o.pnl < 0 ? "text-red-400" : ""}`}>{o.pnl != null ? `${o.pnl}$` : "—"}</td>
              <td className="px-2"><RValue r={o.r} /></td>
              <td className="px-2">{["queued", "placed", "filled"].includes(o.status) && <button data-testid={`tn-order-${i}-close`} onClick={() => close(o.id)} className="text-neutral-500 hover:text-red-400" title="закрыть"><X className="w-3.5 h-3.5" /></button>}</td>
            </tr>))}</tbody></table></div>)}
    </Panel>
  );
};

/** Independent Bybit testnet account: config, balance, per-source results, trades. */
export const TestnetPanel = () => {
  const [d, setD] = useState(null);
  const [strats, setStrats] = useState([]);
  const load = useCallback(() => Promise.all([api.get("/testnet"), api.get("/tester/strategies")]).then(([a, b]) => { setD(a.data); setStrats(b.data); }), []);
  useEffect(() => { load(); const t = setInterval(load, 15000); return () => clearInterval(t); }, [load]);
  if (!d) return <div className="text-sm text-neutral-500">Загрузка…</div>;
  const st = d.state || {};
  const by = (k) => d.by[k] || { n: 0, wins: 0, pnl: 0, r: 0 };
  return (
    <div className="space-y-4" data-testid="tn-panel">
      <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
        <Metric label="Баланс тестнета" value={st.equity != null ? `${st.equity.toFixed(2)}$` : "—"} sub={st.error ? st.error : st.at ? `обновлено ${fmtDate(st.at)}` : "нет связи"} tone={st.error ? "text-red-300" : "text-white"} testId="tn-balance" />
        {[["main", "Основная модель"], ["tester", "Тестовые стратегии"]].map(([k, l]) => (
          <Metric key={k} label={l} value={`${by(k).r > 0 ? "+" : ""}${by(k).r}R`} sub={`${by(k).n} сделок · ${by(k).wins} в плюс · ${by(k).pnl}$`} tone={by(k).r >= 0 ? "text-emerald-400" : "text-red-400"} testId={`tn-sum-${k}`} />))}
        <Metric label="Режим" value={MODES.find((m) => m[0] === d.config.mode)?.[1]} sub={d.config.env} testId="tn-mode-now" />
      </div>
      <Config cfg={d.config} strategies={strats} onSaved={load} />
      <Orders orders={d.orders} reload={load} />
    </div>
  );
};
