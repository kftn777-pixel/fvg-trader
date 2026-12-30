import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api, STRATEGIES, STRATEGY_NAMES, STATUS_RU, PHASE_RU, fmtPrice, fmtDate, stratLabel } from "@/lib/api";
import { Panel, StatusBadge, RValue } from "@/components/Primitives";
import { TradeDrawer } from "@/components/TradeDrawer";
import { BreakoutCard } from "@/components/breakouts/BreakoutCard";
import { MoneyCells, MONEY_HEADERS } from "@/components/journal/MoneyCells";
import SetupObservations from "@/components/journal/SetupObservations";
import { CompoundToggle } from "@/components/journal/CompoundToggle";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";

const ALL = "__all";
const Filter = ({ value, onChange, options, placeholder, testId }) => (
  <Select value={value || ALL} onValueChange={(v) => onChange(v === ALL ? "" : v)}>
    <SelectTrigger data-testid={testId} className="w-44 h-9 text-xs font-mono"><SelectValue placeholder={placeholder} /></SelectTrigger>
    <SelectContent className="bg-[#111111]">
      <SelectItem value={ALL} className="text-xs">{placeholder}: все</SelectItem>
      {options.map(([v, l]) => <SelectItem key={v} value={v} className="text-xs font-mono">{l}</SelectItem>)}
    </SelectContent>
  </Select>
);

const SOURCES = [["live", "Живые"], ["backtest", "Бэктест"], ["demo", "Демо"]];
const SourceTabs = ({ value, onChange }) => (
  <div className="flex border border-[#262626] h-9" data-testid="journal-source-tabs">
    {SOURCES.map(([k, l]) => (
      <button key={k} data-testid={`journal-source-${k}`} onClick={() => onChange(k)}
        className={`px-4 text-xs transition-colors duration-150 ${value === k ? "bg-[#3b82f6] text-white" : "text-neutral-400 hover:text-white"}`}>{l}</button>
    ))}
  </div>
);

export default function Journal() {
  const [rows, setRows] = useState([]);
  const [pairs, setPairs] = useState([]);
  const [f, setF] = useState(() => ({ symbol: "", strategy: "", status: "", source: localStorage.getItem("journal_source") || "live" }));
  const [sp, setSp] = useSearchParams();
  const [openId, setOpenId] = useState(sp.get("trade"));
  const [boId, setBoId] = useState(sp.get("bo"));
  const load = () => {
    const params = Object.fromEntries(Object.entries(f).filter(([, v]) => v));
    api.get("/trades", { params: { ...params, limit: 500, money: true } }).then((r) => setRows(r.data));
  };
  useEffect(() => { api.get("/settings").then((r) => setPairs(r.data.pairs)); }, []);
  useEffect(load, [f]);
  const set = (k) => (v) => setF((p) => ({ ...p, [k]: v }));

  return (
    <div className="space-y-6">
      <div>
        <h1 className="font-display font-bold tracking-tight text-3xl sm:text-4xl lg:text-5xl">Журнал</h1>
        <p className="text-neutral-500 text-sm mt-2">Каждое событие идемпотентно: символ + стратегия + бар + событие.</p>
      </div>
      <SetupObservations />
      <div className="flex flex-wrap gap-3">
        <Filter testId="filter-symbol" value={f.symbol} onChange={set("symbol")} placeholder="Пара" options={pairs.map((p) => [p, p])} />
        <Filter testId="filter-strategy" value={f.strategy} onChange={set("strategy")} placeholder="Стратегия" options={[...STRATEGIES.map((s) => [s, STRATEGY_NAMES[s]]), ["BO", "Пробой W"]]} />
        <Filter testId="filter-status" value={f.status} onChange={set("status")} placeholder="Статус" options={Object.entries(STATUS_RU)} />
        <SourceTabs value={f.source} onChange={(v) => { localStorage.setItem("journal_source", v); set("source")(v); }} />
        <CompoundToggle onChange={load} source={f.source} />
        <span className="ml-auto self-center font-mono text-xs text-neutral-500" data-testid="journal-count">{rows.length} записей</span>
      </div>
      <Panel testId="journal-table-panel" className="!p-0">
        <div className="overflow-x-auto scroll-thin -m-4">
          <table className="w-full text-sm" data-testid="journal-table">
            <thead className="sticky top-0 bg-[#111111]">
              <tr className="text-left text-[11px] uppercase tracking-[0.12em] text-neutral-500 border-b border-[#262626]">
                {["Время", "Пара", "Стратегия", "Напр.", "Фаза", "Вход", "Стоп", "Тейк", "R:R", "Цель", "Статус", "Итог", ...MONEY_HEADERS, "Я"].map((h) => <th key={h} className="px-3 py-3 font-medium whitespace-nowrap">{h}</th>)}
              </tr>
            </thead>
            <tbody>
              {rows.map((t, i) => (
                <tr key={t.id} data-testid={`journal-row-${i}`} onClick={() => (t.kind === "bo" ? setBoId(t.id) : setOpenId(t.id))} className="border-b border-[#1a1a1a] hover:bg-[#1a1a1a] cursor-pointer transition-colors duration-100">
                  <td className="px-3 py-2 font-mono text-xs text-neutral-400 whitespace-nowrap">{fmtDate(t.setup_time)}</td>
                  <td className="px-3 py-2 font-mono font-bold">{t.symbol}</td>
                  <td className="px-3 py-2 font-mono text-xs" data-testid={`journal-strategy-${i}`}>{t.kind === "bo" ? "BO Пробой W" : stratLabel(t.strategy)}</td>
                  <td className={`px-3 py-2 font-mono text-xs ${t.direction === "long" ? "text-emerald-400" : "text-red-400"}`}>{t.direction === "long" ? "L" : "S"}</td>
                  <td className="px-3 py-2 text-xs">{PHASE_RU[t.phase] || t.phase}</td>
                  <td className="px-3 py-2 font-mono text-xs">{fmtPrice(t.entry, t.symbol)}</td>
                  <td className="px-3 py-2 font-mono text-xs text-red-300">{t.source === "backtest" ? "—" : fmtPrice(t.sl, t.symbol)}</td>
                  <td className="px-3 py-2 font-mono text-xs text-emerald-300">{t.source === "backtest" ? "—" : fmtPrice(t.tp, t.symbol)}</td>
                  <td className="px-3 py-2 font-mono text-xs">{t.rr ? `1:${Number(t.rr).toFixed(1)}` : "—"}</td>
                  <td className="px-3 py-2 text-xs">{t.kind === "bo" ? t.tp_label || "—" : t.target_type === "fractal" ? "фрактал" : "фикс."}{t.tight ? " ·близко" : ""}</td>
                  <td className="px-3 py-2"><StatusBadge status={t.status} label={STATUS_RU[t.status]} /></td>
                  <td className="px-3 py-2"><RValue r={t.result_r ?? t.manual_r} />{t.manual && <span className="block text-[10px] text-amber-300/80" data-testid={`journal-manual-${i}`}>вручную</span>}</td>
                  <MoneyCells m={t.money} i={i} />
                  <td className="px-3 py-2 font-mono text-xs text-neutral-400">{t.user_decision === "took" ? "взял" : t.user_decision === "skipped" ? "пропуск" : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {!rows.length && <div className="p-8 text-center text-sm text-neutral-500" data-testid="journal-empty">Записей нет</div>}
        </div>
      </Panel>
      {boId && <BreakoutCard id={boId} onClose={() => setBoId(null)} />}
      <TradeDrawer tradeId={openId} onClose={() => { setOpenId(null); if (sp.get("trade")) setSp({}, { replace: true }); }} onChange={load} />
    </div>
  );
}
