import { useState } from "react";
import { STRATEGIES } from "@/lib/api";

const METRICS = [
  ["winrate", "Винрейт %"], ["avg_r", "Средний R"], ["expectancy", "Матожидание"], ["pf", "PF"], ["n", "Сделок"],
];

const scale = (metric, v) => {
  const ranges = { winrate: [25, 60], avg_r: [-0.5, 0.6], expectancy: [-0.5, 0.6], pf: [0.5, 2.2] };
  if (metric === "n") return `rgba(59,130,246,${Math.min(0.15 + v / 60, 0.9)})`;
  const [a, b] = ranges[metric];
  const x = Math.max(0, Math.min(1, (v - a) / (b - a)));
  const r = Math.round(127 - x * 107), g = Math.round(29 + x * 110), bl = Math.round(29 + x * 45);
  return `rgb(${r},${g},${bl})`;
};

const fmt = (m, v) => (m === "winrate" ? v.toFixed(0) : m === "n" ? v : v.toFixed(2));

export const Heatmap = ({ matrix, pairs, onSelect, selected, onCell }) => {
  const [metric, setMetric] = useState("winrate");
  const rows = pairs.filter((p) => matrix[p]);
  return (
    <div>
      <div className="flex flex-wrap gap-1 mb-4" data-testid="heatmap-metric-tabs">
        {METRICS.map(([k, l]) => (
          <button key={k} data-testid={`heatmap-metric-${k}`} onClick={() => setMetric(k)}
            className={`px-3 py-1.5 text-xs border-b-2 transition-colors duration-150 ${metric === k ? "border-[#3b82f6] text-white" : "border-transparent text-neutral-500 hover:text-white"}`}>{l}</button>
        ))}
        <span className="ml-auto text-[11px] text-neutral-500 self-center flex items-center gap-2"><span className="w-3 h-3 border border-dashed border-amber-400 inline-block" /> &lt; 30 сделок — не вывод</span>
      </div>
      {!rows.length ? <div className="text-sm text-neutral-500" data-testid="heatmap-empty">Нет закрытых сделок</div> : (
        <div className="overflow-x-auto scroll-thin">
          <div className="grid gap-[2px] min-w-[560px]" style={{ gridTemplateColumns: `90px repeat(${STRATEGIES.length}, minmax(80px,1fr))` }} data-testid="heatmap-grid">
            <div />
            {STRATEGIES.map((s) => <div key={s} className="font-mono text-[11px] text-neutral-400 text-center py-1">{s}</div>)}
            {rows.map((p) => (
              <div key={p} className="contents">
                <button data-testid={`heatmap-row-${p}`} onClick={() => onSelect(p)}
                  className={`font-mono text-xs text-left px-2 py-2 hover:text-white transition-colors ${selected === p ? "text-[#3b82f6]" : "text-neutral-300"}`}>{p}</button>
                {STRATEGIES.map((s) => {
                  const c = matrix[p][s];
                  if (!c) return <div key={s} className="bg-[#0d0d0d] border border-[#1a1a1a]" />;
                  return (
                    <div key={s} data-testid={`heatmap-cell-${p}-${s}`} title={`${p} · ${s}\nсделок ${c.n} · WR ${c.winrate}% · БУ ${c.be ?? 0} · avgR ${c.avg_r} · PF ${c.pf}`}
                      onClick={() => onCell?.(p, s)}
                      className={`relative font-mono text-xs text-center py-2 ${onCell ? "cursor-pointer" : "cursor-default"} hover:brightness-125 transition-[filter] ${c.low_sample ? "border border-dashed border-amber-400/60 opacity-60" : ""}`}
                      style={{ background: scale(metric, c[metric]) }}>
                      {fmt(metric, c[metric])}
                      <span className="absolute right-1 bottom-0 text-[8px] text-white/60">{c.n}</span>
                    </div>
                  );
                })}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
};
