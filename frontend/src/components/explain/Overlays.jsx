import { useState } from "react";
import { PHASE_RU, fmtPrice, fmtDate } from "@/lib/api";
import { TradeExplain } from "@/components/explain/TradeExplain";

const PH_COLOR = { trend: "#10b981", correction: "#eab308", range: "#a3a3a3" };

export const PhaseMap = ({ phases, names }) => (
  <div className="grid grid-cols-1 md:grid-cols-3 gap-3" data-testid="about-phases">
    {phases.map((p) => (
      <div key={p.key} data-testid={`about-phase-${p.key}`} className="bg-[#111111] border border-[#262626] p-4 relative overflow-hidden">
        <div className="absolute inset-x-0 top-0 h-0.5" style={{ background: PH_COLOR[p.key] }} />
        <svg viewBox="0 0 120 34" className="w-full h-9 mb-2" aria-hidden="true">
          <polyline fill="none" stroke={PH_COLOR[p.key]} strokeWidth="2" points={p.key === "trend" ? "0,30 20,24 35,26 55,16 70,18 90,8 120,2" : p.key === "correction" ? "0,4 25,10 40,8 60,18 75,15 95,26 120,24" : "0,17 15,8 30,25 45,9 60,26 75,8 90,25 105,9 120,17"} />
        </svg>
        <div className="font-display font-bold">{p.name}</div>
        <p className="text-xs text-neutral-400 mt-1">{p.why}</p>
        <div className="text-[11px] font-mono text-neutral-500 mt-2">{p.strategies.map((k) => names[k] || k).join(" · ") || "—"}</div>
      </div>
    ))}
  </div>
);

export const Overlays = ({ items }) => (
  <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3" data-testid="about-overlays">
    {items.map((o) => (
      <div key={o.key} data-testid={`about-overlay-${o.key}`} className={`border p-3 transition-colors duration-150 ${o.on ? "border-amber-500/40 bg-amber-500/[0.05]" : "border-[#262626] bg-[#0d0d0d]"}`}>
        <div className="flex items-center gap-2">
          <span className={`w-2 h-2 rounded-full ${o.on ? "bg-amber-400" : "bg-neutral-700"}`} />
          <span className="text-sm font-semibold text-white">{o.title}</span>
          <span className={`ml-auto text-[10px] font-mono ${o.on ? "text-amber-300" : "text-neutral-600"}`}>{o.on ? "включено" : "выключено"}</span>
        </div>
        <p className="text-xs text-neutral-400 mt-1.5">{o.text}</p>
      </div>
    ))}
  </div>
);

export const ActiveNow = ({ rows }) => {
  const [ex, setEx] = useState(null);
  if (!rows.length) return <p className="text-sm text-neutral-500" data-testid="about-active-empty">Сейчас открытых и ожидающих сделок нет.</p>;
  return (
    <div className="overflow-x-auto scroll-thin">
      <table className="w-full text-sm" data-testid="about-active">
        <thead><tr className="text-left text-[10px] uppercase tracking-[0.12em] text-neutral-500 border-b border-[#262626]">
          {["Инструмент", "Стратегия", "Статус", "Вход", "Стоп", "Тейк", "Фаза W", "Сигнал", ""].map((h) => <th key={h} className="px-2 py-2 font-medium">{h}</th>)}</tr></thead>
        <tbody>{rows.map((r, i) => (
          <tr key={`${r.kind}${r.id}`} className="border-b border-[#1a1a1a] hover:bg-[#151515]" data-testid={`about-active-row-${i}`}>
            <td className="px-2 py-1.5 font-mono font-bold">{r.symbol} <span className={r.direction === "long" ? "text-emerald-400" : "text-red-400"}>{r.direction === "long" ? "↑" : "↓"}</span></td>
            <td className="px-2 py-1.5 text-xs text-neutral-300">{r.name}</td>
            <td className="px-2 py-1.5 text-xs">{r.status === "open" ? "открыта" : "ждёт входа"}</td>
            {[r.entry, r.sl, r.tp].map((v, j) => <td key={j} className="px-2 py-1.5 font-mono text-xs">{fmtPrice(v, r.symbol)}</td>)}
            <td className="px-2 py-1.5 text-xs text-neutral-400">{PHASE_RU[r.phase] || r.phase || "—"}</td>
            <td className="px-2 py-1.5 font-mono text-[11px] text-neutral-500">{fmtDate(r.setup_time)}</td>
            <td className="px-2 py-1.5"><button data-testid={`about-active-why-${i}`} onClick={() => setEx(r)} className="text-xs text-amber-300 hover:underline">Почему?</button></td>
          </tr>))}</tbody>
      </table>
      {ex && <TradeExplain kind={ex.kind} id={ex.id} onClose={() => setEx(null)} />}
    </div>
  );
};
