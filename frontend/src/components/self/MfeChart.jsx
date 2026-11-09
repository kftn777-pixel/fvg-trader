import { stratLabel } from "@/lib/api";
import { ChartBox } from "@/components/ChartBox";
import { COLORS } from "@/components/self/TagDrillParts";

export const KIND_COLORS = { forex: "#38bdf8", metals: "#fcd34d", commodities: "#84cc16", indices: "#f472b6", stocks: "#fb7185", crypto: "#2dd4bf" };

const Seg = ({ x, color, text, testId }) => (
  <div data-testid={testId} title={`${x.name}: ${x.n} сделок · ${x.pct}%`} style={{ width: `${x.pct}%`, background: color }}
    className="h-full flex items-center justify-center overflow-hidden border-r border-black/40 last:border-r-0">
    {x.pct >= 9 && <span className="text-[9px] font-bold text-black/80 whitespace-nowrap px-0.5 truncate">{text} {x.pct}%</span>}
  </div>
);

const Row = ({ b, max, i, tall }) => (
  <div data-testid={`mfe-row-${i}`} className="grid grid-cols-[70px_1fr_88px] items-center gap-2">
    <span className="font-mono text-[11px] text-neutral-400 text-right">{b.label}</span>
    <div className={`${tall ? "h-16" : "h-8"} relative`}>
      {b.n > 0 && (
        <div className="h-full flex flex-col gap-px" style={{ width: `${Math.max((b.n / max) * 100, 1.5)}%` }}>
          <div className="flex-1 flex" data-testid={`mfe-row-${i}-strategies`}>
            {b.by_strategy.map((x) => <Seg key={x.key} x={x} color={COLORS[x.key] || "#64748b"} text={x.pct >= 30 ? stratLabel(x.key) : x.key} testId={`mfe-row-${i}-s-${x.key}`} />)}
          </div>
          <div className="flex-1 flex" data-testid={`mfe-row-${i}-kinds`}>
            {b.by_kind.map((x) => <Seg key={x.key} x={x} color={KIND_COLORS[x.key] || "#94a3b8"} text={x.name} testId={`mfe-row-${i}-k-${x.key}`} />)}
          </div>
        </div>
      )}
    </div>
    <span className="font-mono text-[11px] text-neutral-300">{b.n} <span className="text-neutral-600">· {b.pct}%</span></span>
  </div>
);

const Legend = ({ items, colors, title }) => (
  <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-neutral-400">
    <span className="text-neutral-600">{title}:</span>
    {items.map(([k, name]) => <span key={k} className="flex items-center gap-1"><span className="w-2.5 h-2.5" style={{ background: colors[k] || "#64748b" }} />{name}</span>)}
  </div>
);

export const MfeChart = ({ h }) => {
  if (!h?.n) return <p className="text-xs text-neutral-500">Нет данных о ходе сделок в плюс (MFE) — перезапустите самоанализ.</p>;
  const max = Math.max(...h.buckets.map((b) => b.n), 1);
  const strats = new Map(), kinds = new Map();
  h.buckets.forEach((b) => { b.by_strategy.forEach((x) => strats.set(x.key, stratLabel(x.key))); b.by_kind.forEach((x) => kinds.set(x.key, x.name)); });
  return (
    <div data-testid="mfe-chart" className="space-y-2">
      <div className="text-[11px] uppercase tracking-[0.15em] text-neutral-500">Сколько сделки прошли в плюс до стопа (в R риска) · верх полосы — стратегии, низ — типы активов</div>
      <ChartBox testId="mfe-chart-box" title="Сколько сделки прошли в плюс до стопа">
        {(full) => (<div className="space-y-2 pr-8">
          <div className="space-y-1">{[...h.buckets].reverse().map((b, i) => <Row key={b.label} b={b} max={max} tall={full} i={h.buckets.length - 1 - i} />)}</div>
          <div className="grid grid-cols-[70px_1fr_88px] gap-2 text-[10px] font-mono text-neutral-600">
            <span className="text-right">R ↑</span>
            <div className="flex justify-between border-t border-[#262626] pt-1"><span>0</span><span>{Math.round(max / 2)}</span><span>{max} сделок →</span></div>
            <span />
          </div>
          <Legend title="Стратегии" items={[...strats]} colors={COLORS} />
          <Legend title="Активы" items={[...kinds]} colors={KIND_COLORS} />
        </div>)}
      </ChartBox>
      {h.missing > 0 && <p className="text-[11px] text-neutral-600">Без данных о ходе в плюс: {h.missing} сделок.</p>}
    </div>
  );
};
