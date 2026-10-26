import { useCallback, useEffect, useState } from "react";
import { api, PHASE_RU } from "@/lib/api";
import { Panel, RValue } from "@/components/Primitives";
import { BreakoutCard } from "@/components/breakouts/BreakoutCard";

const RES = [["all", "Все пробои"], ["trades", "Все сделки"], ["tp", "Тейк"], ["sl", "Стоп"], ["open", "Открыта"], ["timeout", "По времени"], ["rule_exit", "Закрыта по правилу"], ["rule", "Изменена правилом"], ["no_trade", "Без сделки"]];
const KINDS = [["all", "Любой тип"], ["continuation", "Продолжение"], ["false_break", "Ложный пробой"]];
const TR = { open: "в позиции", tp: "тейк", sl: "стоп", timeout: "по времени", no_target: "нет цели", no_stop: "нет стопа", pending: "лимит ждёт", no_fill: "не исполнен", rule_exit: "по правилу", dfvg_wait: "ждёт выхода из D FVG", dfvg_cancel: "отменена (D FVG)", dfvg_low_rr: "отменена (R:R<2 после D FVG)", dfvg_expired: "отменена (нет выхода из D FVG)", no_lot: "пропущена (мин. лот)" };
const fp = (p) => (p == null ? "—" : Number(Number(p).toPrecision(6)));
const dt = (t) => new Date(t * 1000).toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", year: "2-digit", hour: "2-digit", minute: "2-digit" });
const sel = "h-8 bg-[#0a0a0a] border border-[#262626] px-2 text-xs text-neutral-200";

export const BreakoutTrades = ({ tick }) => {
  const [q, setQ] = useState({ symbol: "", result: "all", kind: "all", include_muted: false, page: 1, size: 50 });
  const [d, setD] = useState(null);
  const [open, setOpen] = useState(-1);
  const load = useCallback(() => api.get("/breakouts/list", { params: { ...q, symbol: q.symbol || undefined } }).then((r) => setD(r.data)), [q]);
  useEffect(() => { load(); }, [load, tick]);
  const set = (k, v) => setQ((x) => ({ ...x, [k]: v, page: k === "page" ? v : 1 }));
  const items = d?.items || [];
  const pages = d ? Math.max(1, Math.ceil(d.total / d.size)) : 1;
  return (
    <Panel title={`Пробои и сделки · ${d?.total ?? 0}`} testId="bo-trades">
      <div className="flex flex-wrap items-center gap-2 mb-3">
        <select data-testid="bo-f-symbol" value={q.symbol} onChange={(e) => set("symbol", e.target.value)} className={sel}>
          <option value="">Все инструменты</option>{d?.symbols.map((s) => <option key={s.symbol} value={s.symbol}>{s.name}</option>)}
        </select>
        <select data-testid="bo-f-result" value={q.result} onChange={(e) => set("result", e.target.value)} className={sel}>{RES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
        <select data-testid="bo-f-kind" value={q.kind} onChange={(e) => set("kind", e.target.value)} className={sel}>{KINDS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
        <label className="flex items-center gap-1.5 text-xs text-neutral-400"><input data-testid="bo-f-muted" type="checkbox" checked={q.include_muted} onChange={(e) => set("include_muted", e.target.checked)} />включая отключённые и отфильтрованные</label>
      </div>
      <div className="overflow-x-auto scroll-thin">
        <table className="w-full text-sm">
          <thead><tr className="text-[11px] uppercase tracking-wider text-neutral-500 text-left">
            <th className="py-1 font-normal">Свеча H4</th><th className="font-normal">Инструмент</th><th className="font-normal">Пробой</th><th className="font-normal">Фаза</th>
            <th className="font-normal">Сценарий</th><th className="font-normal">Сделка</th><th className="font-normal text-right">R:R</th><th className="font-normal text-right">Результат</th>
          </tr></thead>
          <tbody>{items.map((e, i) => (
            <tr key={e.id} data-testid={`bo-trade-row-${i}`} onClick={() => setOpen(i)} className="border-t border-[#1a1a1a] hover:bg-[#151515] cursor-pointer transition-colors">
              <td className="py-2 font-mono text-xs">{dt(e.bar_t)}</td>
              <td>{e.name}{e.user === "entered" && <span className="ml-1 text-[10px] text-[#c084fc]">● вошёл</span>}</td>
              <td className={`font-mono text-xs ${e.side === "up" ? "text-emerald-400" : "text-red-400"}`}>{e.side === "up" ? "↑" : "↓"} {fp(e.level)}</td>
              <td className="text-xs">{PHASE_RU[e.phase?.phase] || e.phase?.phase}</td>
              <td className="text-xs">{e.kind === "continuation" ? "Продолжение" : "Ложный"} {e.arrow}</td>
              <td className="text-xs">{e.trade ? <><span className={e.trade.direction === "long" ? "text-emerald-400" : "text-red-400"}>{e.trade.direction === "long" ? "L" : "S"}</span> {TR[e.trade.status]}</> : <span className="text-neutral-600">{e.status === "watching" ? "ждёт FVG" : "нет FVG"}</span>}</td>
              <td className="text-right font-mono text-xs">{e.trade?.rr ? `1:${e.trade.rr}` : "—"}</td>
              <td className="text-right text-xs"><RValue r={e.trade?.result_r} /></td>
            </tr>
          ))}</tbody>
        </table>
        {items.length === 0 && <div className="text-sm text-neutral-500 py-4" data-testid="bo-trades-empty">Ничего не найдено.</div>}
      </div>
      <div className="flex items-center justify-between mt-3 text-xs text-neutral-400">
        <span data-testid="bo-trades-pageinfo">Стр. {q.page} из {pages}</span>
        <div className="flex gap-2">
          <button data-testid="bo-trades-prev" disabled={q.page <= 1} onClick={() => set("page", q.page - 1)} className="h-8 px-3 border border-[#262626] disabled:opacity-30 hover:border-neutral-500">← Назад</button>
          <button data-testid="bo-trades-next" disabled={q.page >= pages} onClick={() => set("page", q.page + 1)} className="h-8 px-3 border border-[#262626] disabled:opacity-30 hover:border-neutral-500">Вперёд →</button>
        </div>
      </div>
      <BreakoutCard id={items[open]?.id} onClose={() => setOpen(-1)}
        onPrev={open > 0 ? () => setOpen(open - 1) : null} onNext={open >= 0 && open < items.length - 1 ? () => setOpen(open + 1) : null} />
    </Panel>
  );
};
