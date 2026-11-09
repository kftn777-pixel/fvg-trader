import { Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { fwdTs } from "./BalanceChart";
import { ChartBox } from "@/components/ChartBox";

const num = (v, d = 1) => Number(v).toLocaleString("ru-RU", { maximumFractionDigits: d, minimumFractionDigits: d });
export const signed = (v, d = 1, suf = "") => `${v > 0 ? "+" : ""}${num(v, d)}${suf}`;

const Kpi = ({ label, value, sub, tone = "text-white", testId, big }) => (
  <div data-testid={testId} className={`bg-[#111111] border border-[#262626] p-5 hover:-translate-y-0.5 hover:border-neutral-600 transition-[transform,border-color] duration-200 ${big ? "col-span-2 border-t-2 border-t-emerald-500" : ""}`}>
    <div className="text-[11px] uppercase tracking-[0.2em] text-neutral-500">{label}</div>
    <div className={`font-mono font-bold mt-3 whitespace-nowrap ${big ? "text-4xl sm:text-5xl" : "text-2xl xl:text-3xl"} ${tone}`}>{value}</div>
    {sub && <div className="text-xs text-neutral-500 mt-2 font-mono">{sub}</div>}
  </div>
);

export const HeroKpis = ({ d }) => (
  <div className="grid grid-cols-2 md:grid-cols-4 lg:grid-cols-8 gap-3" data-testid="showcase-kpis">
    <Kpi big testId="kpi-return" label="Доходность" value={signed(d.return_pct, 0, "%")} tone="text-emerald-400" sub={`медиана ${signed(d.median_year_pct, 0, "%")} в год · риск ${d.risk_pct}% на сделку`} />
    <Kpi testId="kpi-winrate" label="Винрейт" value={`${num(d.total.winrate)}%`} sub={`${d.total.wins} прибыльных`} />
    <Kpi testId="kpi-pf" label="Profit factor" value={num(d.total.pf, 2)} tone="text-[#eab308]" />
    <Kpi testId="kpi-dd" label="Макс. просадка" value={`−${num(d.max_dd_pct)}%`} tone="text-red-400" sub={`${num(d.max_dd_r)}R`} />
    <Kpi testId="kpi-trades" label="Сделок" value={d.total.n.toLocaleString("ru-RU")} sub={`${d.pairs} инструментов`} />
    <Kpi testId="kpi-months" label="Месяцев в плюсе" value={`${num(d.profitable_months, 0)}%`} sub={`из ${d.months}`} tone="text-emerald-400" />
    <Kpi testId="kpi-period" label="Период" value={`${num(d.years)} г.`} sub={`${d.period[0].slice(0, 7)} — ${d.period[1].slice(0, 7)}`} />
  </div>
);

const tip = { contentStyle: { background: "#111", border: "1px solid #262626", fontFamily: "JetBrains Mono", fontSize: 12 }, labelStyle: { color: "#a3a3a3" } };

const yearTicks = (curve) => {
  const a = curve[0].ts, b = curve[curve.length - 1].ts;
  if (b - a < 400 * 864e5) {
    const d = new Date(a), out = [];
    for (let m = new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 1, 1)); m.getTime() <= b; m = new Date(Date.UTC(m.getUTCFullYear(), m.getUTCMonth() + 1, 1))) out.push(m.getTime());
    return out;
  }
  const y0 = Number(curve[0].t.slice(0, 4)) + 1;
  const y1 = Number(curve[curve.length - 1].t.slice(0, 4));
  return Array.from({ length: Math.max(y1 - y0 + 1, 0) }, (_, i) => Date.UTC(y0 + i, 0, 1));
};
const yearOf = (ts) => {
  const d = new Date(ts);
  return d.getUTCMonth() ? `${String(d.getUTCMonth() + 1).padStart(2, "0")}.${String(d.getUTCFullYear()).slice(2)}` : d.getUTCFullYear();
};

export const EquityChart = ({ d }) => (
  <div className="lg:col-span-2 bg-[#111111] border border-[#262626] p-5 flex flex-col" data-testid="showcase-equity">
    <div className="flex flex-wrap items-baseline gap-x-3 mb-4">
      <h3 className="font-display font-bold text-lg">Кривая капитала</h3>
      <span className="text-xs text-neutral-500 font-mono">накопленный результат в R (1R = риск одной сделки) · как «Кривая капитала · портфель» в Статистике{d.source === "all" && d.basis?.fwd_start ? " · жёлтым — период форварда" : ""}</span>
    </div>
    <ChartBox className="flex-1 min-h-[260px]" testId="showcase-equity-chart" title="Кривая капитала в R">
      <ResponsiveContainer>
        <AreaChart data={d.curve} margin={{ left: 0, right: 8, top: 8 }}>
          <defs><linearGradient id="eqFill" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="#10b981" stopOpacity={0.35} /><stop offset="100%" stopColor="#10b981" stopOpacity={0} /></linearGradient></defs>
          <CartesianGrid stroke="#1f1f1f" vertical={false} />
          <XAxis dataKey="ts" type="number" scale="time" domain={["dataMin", "dataMax"]} ticks={yearTicks(d.curve)} tickFormatter={yearOf} tick={{ fill: "#525252", fontSize: 11 }} stroke="#262626" />
          <YAxis tick={{ fill: "#525252", fontSize: 11 }} stroke="#262626" width={56} domain={[(m) => Math.min(0, Math.floor(m)), "auto"]} allowDataOverflow tickFormatter={(v) => `${v}R`} />
          <Tooltip {...tip} labelFormatter={(ts) => new Date(ts).toISOString().slice(0, 10)} formatter={(v, k) => [`${num(v)}R`, k === "r_fwd" ? "капитал · период форварда" : "капитал"]} />
          {d.source === "all" && fwdTs(d) && <ReferenceLine x={fwdTs(d)} stroke="#eab308" strokeDasharray="4 4" label={{ value: "форвард", fill: "#eab308", fontSize: 11, position: "left" }} />}
          <Area type="monotone" dataKey="r_bt" stroke="#10b981" strokeWidth={2} fill="url(#eqFill)" connectNulls={false} isAnimationActive={false} />
          <Area type="monotone" dataKey="r_fwd" stroke="#eab308" strokeWidth={2} fill="#eab308" fillOpacity={0.15} connectNulls={false} isAnimationActive={false} />
        </AreaChart>
      </ResponsiveContainer>
    </ChartBox>
    <div className="text-[11px] uppercase tracking-[0.15em] text-neutral-500 mt-4 mb-1">Просадка от максимума, R</div>
    <ChartBox className="h-24" testId="showcase-dd-chart" title="Просадка от максимума, R">
      <ResponsiveContainer>
        <AreaChart data={d.curve} margin={{ left: 0, right: 8, top: 4 }}>
          <XAxis dataKey="ts" type="number" scale="time" domain={["dataMin", "dataMax"]} hide />
          <YAxis tick={{ fill: "#525252", fontSize: 10 }} stroke="#262626" width={56} tickFormatter={(v) => `${v}R`} />
          <Tooltip {...tip} labelFormatter={(ts) => new Date(ts).toISOString().slice(0, 10)} formatter={(v) => [`${num(v)}R`, "просадка"]} />
          <Area type="monotone" dataKey="dd" stroke="#ef4444" strokeWidth={1} fill="#ef4444" fillOpacity={0.25} />
        </AreaChart>
      </ResponsiveContainer>
    </ChartBox>
  </div>
);

export const YearlyBars = ({ d }) => (
  <div className="bg-[#111111] border border-[#262626] p-5" data-testid="showcase-years">
    <h3 className="font-display font-bold text-lg mb-4">По годам</h3>
    <ChartBox className="h-56" testId="showcase-years-chart" title="Доходность по годам">
      <ResponsiveContainer>
        <BarChart data={d.by_year} margin={{ left: 0, right: 0, top: 8 }}>
          <XAxis dataKey="year" tick={{ fill: "#a3a3a3", fontSize: 11 }} stroke="#262626" />
          <YAxis hide />
          <Tooltip {...tip} cursor={{ fill: "#1a1a1a" }} formatter={(v) => [`${signed(v, 0, "%")}`, "доходность"]} />
          <Bar dataKey="pct" radius={[2, 2, 0, 0]}>{d.by_year.map((y) => <Cell key={y.year} fill={y.pct >= 0 ? "#10b981" : "#ef4444"} />)}</Bar>
        </BarChart>
      </ResponsiveContainer>
    </ChartBox>
    <div className="mt-3 space-y-1 font-mono text-xs">
      {d.by_year.map((y) => (
        <div key={y.year} className="flex justify-between border-b border-[#1a1a1a] py-1" data-testid={`showcase-year-${y.year}`}>
          <span className="text-neutral-400">{y.year}</span><span className="text-neutral-500">{y.n} сд.</span>
          <span className={y.total_r >= 0 ? "text-emerald-400" : "text-red-400"}>{signed(y.total_r, 0, "R")} · {signed(y.pct, 0, "%")}</span>
        </div>
      ))}
    </div>
  </div>
);
