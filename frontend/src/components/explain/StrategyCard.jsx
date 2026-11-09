import { useState } from "react";
import { Eye } from "lucide-react";
import { Schematic } from "@/components/explain/Schematic";
import { StrategyStats } from "@/components/explain/StrategyStats";
import { TradeExplain } from "@/components/explain/TradeExplain";

const List = ({ title, items, color }) => (
  <div>
    <div className={`text-[10px] uppercase tracking-[0.16em] mb-1 ${color}`}>{title}</div>
    <ul className="space-y-1">{items.map((x, i) => <li key={i} className="text-[13px] text-neutral-300 leading-snug pl-3 relative before:content-['›'] before:absolute before:left-0 before:text-neutral-600">{x}</li>)}</ul>
  </div>
);

export const StrategyCard = ({ s, i }) => {
  const [ex, setEx] = useState(null);
  return (
    <article data-testid={`about-strategy-${s.key}`} className="bg-[#111111] border border-[#262626] p-5 space-y-4 animate-[fadeUp_.4s_ease-out_both]" style={{ animationDelay: `${i * 60}ms` }}>
      <header className="flex flex-wrap items-center gap-3">
        <h3 className="font-display font-bold text-xl">{s.name}</h3>
        <span data-testid={`about-on-${s.key}`} className={`text-[10px] font-mono px-2 py-0.5 border ${s.on ? "text-emerald-300 border-emerald-500/40 bg-emerald-500/10" : "text-neutral-500 border-[#333]"}`}>{s.on ? "включена" : "выключена"}</span>
        {s.blocked > 0 && <span className="text-[10px] font-mono text-neutral-500">{s.key === "BO" ? `заглушено инструментов: ${s.blocked}` : `отключено связок: ${s.blocked}`}</span>}
      </header>
      <p className="text-sm text-neutral-400">{s.idea}</p>
      <div className="grid grid-cols-1 xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)] gap-5">
        <div className="space-y-3">
          <Schematic k={s.key} testId={`about-scheme-${s.key}`} />
          <StrategyStats st={s.stats} k={s.key} />
          {s.stats?.example && (
            <button data-testid={`about-example-${s.key}`} onClick={() => setEx(s.stats.example)}
              className="inline-flex items-center gap-2 text-xs h-8 px-3 border border-[#262626] text-neutral-300 hover:border-amber-500/60 hover:text-amber-200 transition-colors duration-150">
              <Eye className="w-3.5 h-3.5" />Последняя сделка на реальном графике</button>
          )}
        </div>
        <div className="space-y-4">
          <List title="Вход" items={s.entry} color="text-blue-400" />
          <List title="Стоп" items={s.stop} color="text-red-400" />
          <List title="Тейк и выход" items={s.take} color="text-emerald-400" />
          {s.filters?.length > 0 && <List title="Фильтры" items={s.filters} color="text-purple-400" />}
        </div>
      </div>
      {ex && <TradeExplain kind={ex.kind} id={ex.id} onClose={() => setEx(null)} />}
    </article>
  );
};
