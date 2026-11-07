import { useCallback, useEffect, useState } from "react";
import { api, STRATEGY_NAMES, PHASE_RU, fmtDate, stratLabel } from "@/lib/api";
import { Panel, RValue } from "@/components/Primitives";
import { TradeCard } from "@/components/stats/TradeCard";

const RES = [["all", "Все результаты"], ["win", "Плюс"], ["loss", "Минус"], ["be", "Безубыток"]];
const fp = (p) => (p == null ? "—" : Number(Number(p).toPrecision(6)));
const sel = "h-8 bg-[#0a0a0a] border border-[#262626] px-2 text-xs text-neutral-200";

export const TradeExplorer = ({ source, asAuto, pairs, pair, onPair, strategy, onStrategy, tick }) => {
  const [q, setQ] = useState({ result: "all", page: 1, size: 50 });
  const [d, setD] = useState(null);
  const [open, setOpen] = useState(-1);
  const load = useCallback(() => api.get("/stats/trades", { params: { ...q, source, as_auto: asAuto, symbol: pair || undefined, strategy: strategy || undefined } }).then((r) => setD(r.data)), [q, source, asAuto, pair, strategy]);
  useEffect(() => { load(); }, [load, tick]);
  useEffect(() => { setQ((x) => ({ ...x, page: 1 })); }, [source, asAuto, pair, strategy]);
  const set = (k, v) => setQ((x) => ({ ...x, [k]: v, page: k === "page" ? v : 1 }));
  const items = d?.items || [];
  const pages = d ? Math.max(1, Math.ceil(d.total / d.size)) : 1;
  const go = async (i) => {
    if (i >= 0 && i < items.length) return setOpen(i);
    const p = q.page + (i < 0 ? -1 : 1);
    if (p < 1 || p > pages) return undefined;
    const r = await api.get("/stats/trades", { params: { ...q, page: p, source, as_auto: asAuto, symbol: pair || undefined, strategy: strategy || undefined } });
    setQ((x) => ({ ...x, page: p }));
    setD(r.data);
    return setOpen(i < 0 ? r.data.items.length - 1 : 0);
  };
  const gIdx = (q.page - 1) * q.size + open;
  return (
    <Panel title={`Сделки · ${d?.total ?? 0} · кликните для разбора`} testId="trade-explorer">
      <div className="flex flex-wrap items-center gap-2 mb-3">
        <select data-testid="tx-f-symbol" value={pair} onChange={(e) => onPair(e.target.value)} className={sel}>
          <option value="">Все пары</option>{(pairs || []).map((p) => <option key={p} value={p}>{p}</option>)}
        </select>
        <select data-testid="tx-f-strategy" value={strategy} onChange={(e) => onStrategy(e.target.value)} className={sel}>
          <option value="">Все стратегии</option>{Object.entries(STRATEGY_NAMES).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
        <select data-testid="tx-f-result" value={q.result} onChange={(e) => set("result", e.target.value)} className={sel}>{RES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
      </div>
      <div className="overflow-x-auto scroll-thin">
        <table className="w-full text-sm">
          <thead><tr className="text-[11px] uppercase tracking-wider text-neutral-500 text-left">
            <th className="py-1 font-normal">Сетап</th><th className="font-normal">Пара</th><th className="font-normal">Стратегия</th><th className="font-normal">Напр.</th>
            <th className="font-normal">Фаза</th><th className="font-normal text-right">Вход</th><th className="font-normal text-right">R:R</th><th className="font-normal pl-4">Диагноз</th><th className="font-normal text-right">Результат</th>
          </tr></thead>
          <tbody>{items.map((t, i) => (
            <tr key={t.id} data-testid={`tx-row-${i}`} onClick={() => setOpen(i)} className="border-t border-[#1a1a1a] hover:bg-[#151515] cursor-pointer transition-colors">
              <td className="py-2 font-mono text-xs">{fmtDate(t.setup_time)}</td>
              <td className="text-xs">{t.symbol}</td>
              <td className="text-xs">{stratLabel(t.strategy)}</td>
              <td className={`text-xs ${t.direction === "long" ? "text-emerald-400" : "text-red-400"}`}>{t.direction === "long" ? "LONG" : "SHORT"}</td>
              <td className="text-xs text-neutral-400">{PHASE_RU[t.phase] || t.phase || "—"}</td>
              <td className="font-mono text-xs text-right">{fp(t.entry)}</td>
              <td className="font-mono text-xs text-right">{t.rr ? `1:${Math.round(t.rr * 100) / 100}` : "—"}</td>
              <td className="text-xs text-[#c084fc] pl-4">{t.tag_label || "—"}</td>
              <td className="text-right" title={t.guard_r0 != null ? `Закрыта защитой маржи · если держать до конца ${t.guard_r0}R` : undefined}>
                {t.grid_r0 != null && <span data-testid={`trade-grid-${t.id}`} title={`Сетка закрытия · без сетки ${t.grid_r0}R`} className="mr-1 text-[10px] text-sky-300">сетка</span>}
                {t.guard_r0 != null && <span data-testid={`trade-guard-${t.id}`} className="mr-1 text-[10px] text-amber-300">защита</span>}<RValue r={t.result_r} />
              </td>
            </tr>
          ))}</tbody>
        </table>
        {!items.length && <div className="text-sm text-neutral-500 py-6 text-center">Нет закрытых сделок по фильтру</div>}
      </div>
      <div className="flex items-center gap-2 mt-3 text-xs">
        <button data-testid="tx-prev-page" disabled={q.page <= 1} onClick={() => set("page", q.page - 1)} className="h-8 px-3 border border-[#262626] disabled:opacity-30">←</button>
        <span data-testid="tx-page" className="font-mono text-neutral-400">{q.page} / {pages}</span>
        <button data-testid="tx-next-page" disabled={q.page >= pages} onClick={() => set("page", q.page + 1)} className="h-8 px-3 border border-[#262626] disabled:opacity-30">→</button>
      </div>
      <TradeCard id={open >= 0 ? items[open]?.id : null} onClose={() => setOpen(-1)}
        onPrev={gIdx > 0 ? () => go(open - 1) : null} onNext={d && gIdx < d.total - 1 ? () => go(open + 1) : null} />
    </Panel>
  );
};
