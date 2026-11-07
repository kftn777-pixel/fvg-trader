import { useState } from "react";
import { stratLabel } from "@/lib/api";
import { RValue } from "@/components/Primitives";

const KIND = { forex: "Форекс", metals: "Металлы", commodities: "Товары", indices: "Индексы", stocks: "Акции", crypto: "Крипто" };

export const ZoneStrip = ({ zone, levels, rr, testId }) => {
  if (!zone || !levels) return <span className="text-[11px] text-neutral-600">мало истории</span>;
  const max = Math.max(zone[1] * 1.25, ...levels, 1);
  const x = (v) => `${Math.min((v / max) * 100, 100)}%`;
  return (
    <div data-testid={testId} className="relative h-5 w-44 bg-[#0a0a0a] border border-[#1f1f1f]" title={`зона ${zone[0]}–${zone[1]}R · уровни ${levels.map((v) => `+${v}R`).join(", ")}${rr ? ` · тейк обычно ≈ ${rr.toFixed(1)}R` : ""}`}>
      <div className="absolute inset-y-0 bg-amber-500/20 border-x border-amber-500/50" style={{ left: x(zone[0]), width: `calc(${x(zone[1])} - ${x(zone[0])})` }} />
      {levels.map((v, i) => <div key={i} className="absolute inset-y-0.5 w-0.5 bg-emerald-400" style={{ left: x(v) }} />)}
      {rr && rr <= max ? <div className="absolute inset-y-0 w-px bg-sky-400" style={{ left: x(rr) }} /> : <span className="absolute right-0.5 top-0 text-[9px] text-sky-400 font-mono">тейк→</span>}
    </div>
  );
};

const Row = ({ r, i }) => (
  <tr data-testid={`cgrid-row-${i}`} className="border-b border-[#1a1a1a] hover:bg-[#151515] transition-colors duration-150">
    <td className="px-2 py-1.5 whitespace-nowrap">
      <div className="font-mono text-xs font-bold text-white">{r.pair}</div>
      <div className="text-[10px] text-neutral-500">{stratLabel(r.strategy)} · {KIND[r.kind] || r.kind}</div>
    </td>
    <td className="px-2 py-1.5 font-mono text-xs text-neutral-300">{r.n}<span className="text-neutral-600"> / {r.n_lv}</span></td>
    <td className="px-2 py-1.5 font-mono text-xs text-amber-200 whitespace-nowrap">{r.zone ? `${r.zone[0]}–${r.zone[1]}R` : "—"}</td>
    <td className="px-2 py-1.5"><ZoneStrip zone={r.zone} levels={r.levels} rr={r.rr} testId={`cgrid-strip-${i}`} />
      {r.src === "kind" && <div className="text-[9px] text-neutral-600 mt-0.5">по типу актива</div>}</td>
    <td className="px-2 py-1.5 text-xs"><RValue r={r.base_r} /></td>
    <td className="px-2 py-1.5 text-xs"><RValue r={r.cg_r} /></td>
    <td className="px-2 py-1.5 text-xs font-semibold" data-testid={`cgrid-gain-${i}`}><RValue r={r.gain_r} /></td>
    <td className="px-2 py-1.5 text-[11px] whitespace-nowrap"><RValue r={r.gain1_r} /> <span className="text-neutral-600">/</span> <RValue r={r.gain2_r} /></td>
    <td className="px-2 py-1.5">{r.rec ? <span data-testid={`cgrid-rec-${i}`} className="text-[10px] font-mono text-emerald-300 border border-emerald-500/40 bg-emerald-500/10 px-1.5 py-0.5">плюс на обеих</span>
      : <span className="text-[10px] text-neutral-600">—</span>}</td>
  </tr>
);

const HEAD = ["Пара · стратегия", "Сделок / с уровнями", "Зона разворота", "Уровни сейчас (зелёные), тейк (синий)", "Без сетки", "По графику", "Прирост", "1-я / 2-я половина", ""];

export const ChartGridTable = ({ rows }) => {
  const [q, setQ] = useState("");
  const [rec, setRec] = useState(false);
  const [all, setAll] = useState(false);
  const xs = rows.filter((r) => (!rec || r.rec) && (!q || r.pair.toLowerCase().includes(q.toLowerCase())));
  const shown = all ? xs : xs.slice(0, 25);
  return (
    <div className="space-y-2" data-testid="cgrid-table-wrap">
      <div className="flex flex-wrap items-center gap-3">
        <input data-testid="cgrid-search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Инструмент…"
          className="h-8 w-44 bg-[#0a0a0a] border border-[#262626] px-2 text-xs font-mono focus:border-amber-500 outline-none transition-colors duration-150" />
        <button data-testid="cgrid-only-rec" onClick={() => setRec(!rec)}
          className={`h-8 px-3 text-xs border transition-colors duration-150 ${rec ? "border-emerald-500/60 text-emerald-300 bg-emerald-500/10" : "border-[#262626] text-neutral-400 hover:border-neutral-500"}`}>
          Только с плюсом на обеих половинах</button>
        <span className="text-[11px] text-neutral-600 font-mono">{xs.length} связок</span>
      </div>
      <div className="overflow-x-auto scroll-thin">
        <table className="w-full text-sm" data-testid="cgrid-table">
          <thead><tr className="text-left text-[10px] uppercase tracking-[0.12em] text-neutral-500 border-b border-[#262626]">
            {HEAD.map((h) => <th key={h} className="px-2 py-2 font-medium whitespace-nowrap">{h}</th>)}</tr></thead>
          <tbody>{shown.map((r, i) => <Row key={r.key} r={r} i={i} />)}</tbody>
        </table>
      </div>
      {xs.length > shown.length && <button data-testid="cgrid-show-all" onClick={() => setAll(true)} className="text-xs text-amber-300 hover:underline">Показать все {xs.length}</button>}
    </div>
  );
};
