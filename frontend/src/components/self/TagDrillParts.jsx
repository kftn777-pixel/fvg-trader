import { Bar, BarChart, CartesianGrid, LabelList, Legend, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Scissors, TrendingUp } from "lucide-react";
import { RValue } from "@/components/Primitives";
import { ChartBox } from "@/components/ChartBox";

export const COLORS = { S1: "#3b82f6", S2: "#22c55e", S3: "#eab308", "R-A": "#a855f7", "R-C": "#f97316", BO: "#06b6d4", MAN: "#94a3b8" };
const col = (k) => COLORS[k] || "#64748b";

export const ShareTable = ({ title, rows, testId }) => (
  <div data-testid={testId} className="space-y-2">
    <div className="text-[11px] uppercase tracking-[0.15em] text-neutral-500">{title}</div>
    {rows.map((r) => (
      <div key={r.key} data-testid={`${testId}-${r.key}`} className="grid grid-cols-[minmax(90px,1fr)_48px_56px_76px] sm:grid-cols-[minmax(110px,1fr)_56px_74px_60px_80px] items-center gap-2 sm:gap-3 text-sm">
        <div>
          <div className="text-neutral-200 truncate">{r.name}</div>
          <div className="h-1 bg-[#1a1a1a] mt-1 relative">
            <div className="h-1 bg-[#a855f7]" style={{ width: `${r.pct}%` }} />
            <div className="absolute top-[-2px] h-2 w-px bg-neutral-400" style={{ left: `${r.pct_all}%` }} title="доля во всех сделках" />
          </div>
        </div>
        <span className="font-mono text-xs text-white text-right">{r.pct}%</span>
        <span className="hidden sm:inline font-mono text-[11px] text-neutral-500 text-right">все: {r.pct_all}%</span>
        <span className={`font-mono text-[11px] text-right ${r.lift >= 1.2 ? "text-amber-300" : r.lift <= 0.8 ? "text-sky-300" : "text-neutral-500"}`}>{r.lift != null ? `×${r.lift}` : "—"}</span>
        <span className="text-right text-xs"><RValue r={r.total_r} /> <span className="font-mono text-[10px] text-neutral-600">{r.n}</span></span>
      </div>
    ))}
  </div>
);

const SegLabel = (k, name) => (p) => {
  const { x, y, width, height, value } = p;
  const v = Array.isArray(value) ? value[1] - value[0] : value;
  if (!v || Math.abs(height) < 16 || width < 30) return null;
  const txt = `${width >= 150 ? name : k} ${v > 0 ? "+" : ""}${Math.round(v)}R`;
  return <text x={x + width / 2} y={y + height / 2} fill="#0a0a0a" fontSize={10} fontWeight={700} textAnchor="middle" dominantBaseline="middle">{txt}</text>;
};

const Tip = ({ active, payload, label }) => {
  if (!active || !payload?.length) return null;
  const row = payload[0].payload;
  return (
    <div className="bg-[#0a0a0a] border border-[#262626] p-2 text-xs font-mono space-y-0.5">
      <div className="text-white">{label} · {row.n} сделок</div>
      {payload.filter((x) => x.value).map((x) => <div key={x.dataKey} style={{ color: x.color }}>{x.name}: {x.value > 0 ? "+" : ""}{x.value}R · {row[`n_${x.dataKey}`]} сд.</div>)}
    </div>
  );
};

export const DrillChart = ({ chart, keys }) => (
  <ChartBox testId="tag-drill-chart" className="h-80" title="Результат по стратегиям">
    <ResponsiveContainer width="100%" height="100%">
      <BarChart data={chart} stackOffset="sign" margin={{ top: 10, right: 10, left: 0, bottom: 0 }}>
        <CartesianGrid stroke="#1a1a1a" vertical={false} />
        <XAxis dataKey="name" tick={{ fill: "#a3a3a3", fontSize: 12 }} axisLine={{ stroke: "#262626" }} tickLine={false} />
        <YAxis tick={{ fill: "#737373", fontSize: 11, fontFamily: "monospace" }} axisLine={false} tickLine={false} tickFormatter={(v) => `${v}R`} width={56} />
        <ReferenceLine y={0} stroke="#525252" />
        <Tooltip content={<Tip />} cursor={{ fill: "#ffffff08" }} />
        <Legend wrapperStyle={{ fontSize: 11 }} />
        {keys.map((k) => (
          <Bar key={k.key} dataKey={k.key} name={k.name} stackId="s" fill={col(k.key)} isAnimationActive={false}>
            <LabelList dataKey={k.key} content={SegLabel(k.key, k.name)} />
          </Bar>
        ))}
      </BarChart>
    </ResponsiveContainer>
  </ChartBox>
);

const part = (x) => (x.part === 1 ? "всю позицию" : `${x.part * 100}% позиции`);

export const AdviceLists = ({ early, stake }) => (
  <div className="grid lg:grid-cols-2 gap-4">
    <div data-testid="tag-drill-early" className="border border-[#262626] bg-[#0a0a0a] p-4 space-y-3">
      <div className="flex items-center gap-2 text-sm font-semibold"><Scissors className="w-4 h-4 text-amber-300" />Лучше закрывать раньше</div>
      {!early.length && <p className="text-xs text-neutral-500">Для типов и стратегий этой группы раннее закрытие не даёт устойчивого выигрыша на новых данных.</p>}
      {early.map((x, i) => (
        <div key={i} data-testid={`tag-drill-early-${i}`} className="text-xs space-y-0.5 border-l-2 border-amber-500/50 pl-3">
          <div className="text-neutral-200"><b>{x.kind_name} · {x.strategy_name}</b> — закрывать {part(x)} на <b className="text-amber-200">+{x.level}R</b></div>
          <div className="font-mono text-neutral-500">+{x.gain_r}R на {x.n} сделках ({x.per_trade > 0 ? "+" : ""}{x.per_trade}R/сд.) · на 2-й половине +{x.gain_oos}R · в этой группе {x.n_in_tag}</div>
        </div>
      ))}
    </div>
    <div data-testid="tag-drill-stake" className="border border-[#262626] bg-[#0a0a0a] p-4 space-y-3">
      <div className="flex items-center gap-2 text-sm font-semibold"><TrendingUp className="w-4 h-4 text-emerald-300" />Можно увеличить ставку</div>
      {!stake.length && <p className="text-xs text-neutral-500">Нет связок тип × стратегия с устойчиво высоким матожиданием на обеих половинах истории.</p>}
      {stake.map((x, i) => (
        <div key={i} data-testid={`tag-drill-stake-${i}`} className="text-xs space-y-0.5 border-l-2 border-emerald-500/50 pl-3">
          <div className="text-neutral-200"><b>{x.kind_name} · {x.strategy_name}</b> — риск <b className="text-emerald-300">×{x.mult}</b></div>
          <div className="font-mono text-neutral-500">матожидание {x.expectancy}R против {x.exp_all}R в среднем · 1-я половина {x.exp_first}R · 2-я {x.exp_oos}R · {x.n} сд. (в группе {x.n_in_tag})</div>
        </div>
      ))}
    </div>
  </div>
);
