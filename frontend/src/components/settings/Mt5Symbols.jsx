import { useCallback, useEffect, useState } from "react";
import { Search } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg } from "@/lib/api";
import { Switch } from "@/components/ui/switch";

const PAGE = 50;
const SWAP_MODE = { 1: "в пунктах", 2: "в валюте символа", 3: "в валюте маржи", 4: "в валюте счёта", 5: "% годовых от текущей цены", 6: "% годовых от цены открытия", 9: "в валюте прибыли" };

const Row = ({ it, onToggle }) => (
  <tr className="border-t border-[#1a1a1a]" data-testid={`mt5-sym-${it.name}`}>
    <td className="py-1.5 font-mono text-xs">{it.name}<span className="block text-[10px] text-neutral-600">{it.desc}</span></td>
    <td className="text-[11px] text-neutral-500">{it.path}</td>
    <td className="font-mono text-[11px]">{it.vol_min ?? "—"} / {it.vol_step ?? "—"}</td>
    <td className="font-mono text-[11px]">{it.spread || "—"}</td>
    <td className="font-mono text-[11px]" data-testid={`mt5-sym-comm-${it.name}`}>{it.comm_lot != null ? it.comm_lot : "—"}</td>
    <td className="font-mono text-[11px] text-neutral-400" title={SWAP_MODE[it.swap_mode] || ""}>{it.swap_mode ? `${it.swap_long} / ${it.swap_short}` : "—"}</td>
    <td className="font-mono text-[11px] text-neutral-400">{it.id.startsWith("MT5:") ? "новый" : it.id}</td>
    {it.group
      ? <td colSpan={2} className="text-[11px] text-neutral-500" data-testid={`mt5-sym-group-${it.name}`}>группа «{it.group}»: движок {it.main ? "вкл" : "выкл"} · пробои {it.bo ? "вкл" : "выкл"}</td>
      : ["main", "bo"].map((k) => (
        <td key={k}><Switch data-testid={`mt5-sym-${k}-${it.name}`} checked={!!it[k]} onCheckedChange={(v) => onToggle(it, k, v)} /></td>
      ))}
  </tr>
);

export const Mt5Symbols = ({ onChange }) => {
  const [q, setQ] = useState("");
  const [cat, setCat] = useState("");
  const [page, setPage] = useState(0);
  const [d, setD] = useState(null);
  const load = useCallback(() => api.get("/mt5/symbols", { params: { q, cat, offset: page * PAGE, limit: PAGE } }).then((r) => setD(r.data)).catch(() => {}), [q, cat, page]);
  useEffect(() => { const id = setTimeout(load, 250); return () => clearTimeout(id); }, [load]);
  const toggle = async (it, scope, on) => {
    try {
      await api.post("/mt5/instruments", { id: it.id, scope, on });
      const where = scope === "main" ? (on ? "движок" : "движка") : (on ? "сканер пробоев" : "сканера пробоев");
      toast.success(`${it.name}: ${on ? "добавлен в" : "убран из"} ${where}`);
      await load(); onChange?.();
    } catch (e) { toast.error(errMsg(e)); }
  };
  if (!d) return null;
  const pages = Math.max(1, Math.ceil(d.total / PAGE));
  return (
    <div className="mt-6 pt-4 border-t border-[#1a1a1a]" data-testid="mt5-symbols">
      <div className="flex flex-wrap items-end gap-3 mb-3">
        <div className="text-[11px] uppercase tracking-[0.15em] text-neutral-500 mr-auto">Символы брокера · {d.total}</div>
        <label className="relative">
          <Search className="w-3.5 h-3.5 absolute left-2.5 top-2.5 text-neutral-500" />
          <input data-testid="mt5-sym-search" value={q} onChange={(e) => { setQ(e.target.value); setPage(0); }} placeholder="поиск: BTC, DAX, Apple…"
            className="w-56 h-9 bg-[#0a0a0a] border border-[#262626] pl-8 pr-3 text-sm font-mono outline-none focus:border-[#3b82f6]" />
        </label>
        <select data-testid="mt5-sym-category" value={cat} onChange={(e) => { setCat(e.target.value); setPage(0); }} className="h-9 bg-[#0a0a0a] border border-[#262626] px-2 text-xs font-mono">
          <option value="">все разделы</option>
          {d.categories.map(([c, n]) => <option key={c} value={c}>{c} · {n}</option>)}
        </select>
      </div>
      <div className="overflow-x-auto scroll-thin max-h-[28rem]">
        <table className="w-full" data-testid="mt5-sym-table">
          <thead><tr className="text-[10px] uppercase tracking-wider text-neutral-500 text-left">
            {["Символ", "Раздел", "Мин. лот / шаг", "Спред", "Комиссия/лот", "Своп L / S", "В приложении", "Движок", "Пробои"].map((h) => <th key={h} className="pb-2 font-medium">{h}</th>)}
          </tr></thead>
          <tbody>{d.items.map((it) => <Row key={it.name} it={it} onToggle={toggle} />)}</tbody>
        </table>
        {!d.items.length && <div className="text-sm text-neutral-500 py-4" data-testid="mt5-sym-empty">Ничего не найдено.</div>}
      </div>
      {pages > 1 && (
        <div className="flex items-center gap-2 mt-3 text-xs font-mono" data-testid="mt5-sym-pages">
          <button data-testid="mt5-sym-prev" disabled={!page} onClick={() => setPage(page - 1)} className="h-7 px-2 border border-[#262626] disabled:opacity-40">←</button>
          <span>{page + 1} / {pages}</span>
          <button data-testid="mt5-sym-next" disabled={page + 1 >= pages} onClick={() => setPage(page + 1)} className="h-7 px-2 border border-[#262626] disabled:opacity-40">→</button>
        </div>
      )}
      <p className="text-[11px] text-neutral-600 mt-3">Символы, которых нет в приложении (крипта, экзотика, акции других бирж), добавляются как «MT5:имя» — свечи только из терминала. Инструменты групп включаются переключателями групп.</p>
    </div>
  );
};
