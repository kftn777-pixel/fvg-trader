import { AreaChart, Area, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid } from "recharts";
import { STRATEGY_NAMES, PHASE_RU } from "@/lib/api";
import { Panel, Metric, LowSample } from "@/components/Primitives";
import { ChartBox } from "@/components/ChartBox";

export const Equity = ({ data, testId }) => (
  <ChartBox testId={testId} className="h-64" title="Кривая капитала, R">
    <ResponsiveContainer width="100%" height="100%">
      <AreaChart data={data.map((d, i) => ({ ...d, i: i + 1 }))} margin={{ left: -10, right: 8, top: 8 }}>
        <CartesianGrid stroke="#1a1a1a" vertical={false} />
        <XAxis dataKey="i" stroke="#525252" fontSize={10} tickLine={false} minTickGap={24} />
        <YAxis stroke="#525252" fontSize={10} tickLine={false} unit="R" />
        <Tooltip contentStyle={{ background: "#111111", border: "1px solid #262626", fontFamily: "JetBrains Mono", fontSize: 12 }}
          labelFormatter={(i) => `Сделка #${i}`} formatter={(v, n, p) => [`${v}R · ${p.payload.t}`, "Капитал"]} />
        <Area type="monotone" dataKey="equity" stroke="#3b82f6" fill="#3b82f633" strokeWidth={1.5} isAnimationActive={false} />
      </AreaChart>
    </ResponsiveContainer>
  </ChartBox>
);

export const Slice = ({ title, data, label = (k) => k, testId }) => (
  <Panel title={title} testId={testId}>
    <table className="w-full text-sm">
      <thead><tr className="text-[10px] uppercase tracking-wider text-neutral-500 text-left">
        <th className="pb-2 font-medium">Срез</th><th className="pb-2 font-medium">N</th><th className="pb-2 font-medium">WR</th><th className="pb-2 font-medium">БУ</th><th className="pb-2 font-medium">avg R</th><th className="pb-2 font-medium">PF</th>
      </tr></thead>
      <tbody>{Object.entries(data || {}).map(([k, m]) => (
        <tr key={k} className="border-t border-[#1a1a1a]">
          <td className="py-1.5 text-xs">{label(k)}{m.low_sample && <span className="text-amber-400 ml-1" title="мало данных">*</span>}</td>
          <td className="py-1.5 font-mono text-xs">{m.n}</td>
          <td className="py-1.5 font-mono text-xs">{m.winrate}%</td>
          <td className="py-1.5 font-mono text-xs text-neutral-500">{m.be ?? 0}</td>
          <td className={`py-1.5 font-mono text-xs ${m.avg_r > 0 ? "text-emerald-400" : "text-red-400"}`}>{m.avg_r}</td>
          <td className="py-1.5 font-mono text-xs">{m.pf}</td>
        </tr>
      ))}</tbody>
    </table>
  </Panel>
);

export const StatTiles = ({ tot, last, p = "stat" }) => (
  <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-4">
    <Metric testId={`${p}-n`} label="Сделок" value={tot.n} sub={tot.low_sample ? "мало данных" : "выборка ок"} />
    <Metric testId={`${p}-winrate`} label="Винрейт (без БУ)" value={`${tot.winrate}%`} sub={`${tot.wins} / ${tot.losses} · БУ ${tot.be}`} />
    <Metric testId={`${p}-avg-r`} label="Средний R" value={tot.avg_r} tone={tot.avg_r > 0 ? "text-emerald-400" : "text-red-400"} />
    <Metric testId={`${p}-expectancy`} label="Матожидание" value={`${tot.expectancy}R`} />
    <Metric testId={`${p}-pf`} label="Profit factor" value={tot.pf} />
    {last}
  </div>
);

export const EquityGrid = ({ s, pair, p = "equity" }) => (
  <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
    <Panel title="Кривая капитала · портфель" testId={`${p}-portfolio-panel`}><Equity data={s.equity_portfolio} testId={`${p}-portfolio`} /></Panel>
    <Panel title={pair ? `Кривая капитала · ${pair}` : "Кривая капитала · пара (выберите в матрице)"} testId={`${p}-pair-panel`}
      right={pair && <LowSample n={s.by_symbol[pair]?.n || 0} />}>
      {pair ? <Equity data={s.equity_by_pair[pair] || []} testId={`${p}-pair`} /> : <div className="h-64 grid place-items-center text-sm text-neutral-500">Кликните пару слева в тепловой карте</div>}
    </Panel>
  </div>
);

const stratLabel = (k) => STRATEGY_NAMES[k] || (k === "BO" ? "Пробой W" : k);

export const Slices = ({ s, p = "slice" }) => (
  <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
    <Slice testId={`${p}-strategy`} title="По стратегии" data={s.by_strategy} label={stratLabel} />
    <Slice testId={`${p}-phase`} title="По фазе" data={s.by_phase} label={(k) => PHASE_RU[k] || k} />
    <Slice testId={`${p}-direction`} title="По направлению" data={s.by_direction} label={(k) => (k === "long" ? "Long" : "Short")} />
    <Slice testId={`${p}-month`} title="По месяцу" data={s.by_month} />
  </div>
);
