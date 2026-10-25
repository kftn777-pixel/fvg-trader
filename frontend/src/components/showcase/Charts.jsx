import { Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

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
    <Kpi big testId="kpi-return" label="Доходность" value={signed(d.return_pct, 0, "%")} tone="text-emerald-400" sub={`≈ ${signed(d.yearly_pct, 0, "%")} в год · риск ${d.risk_pct}% на сделку`} />
    <Kpi testId="kpi-winrate" label="Винрейт" value={`${num(d.total.winrate)}%`} sub={`${d.total.wins} прибыльных`} />
    <Kpi testId="kpi-pf" label="Profit factor" value={num(d.total.pf, 2)} tone="text-[#eab308]" />
    <Kpi testId="kpi-dd" label="Макс. просадка" value={`−${num(d.max_dd_pct)}%`} tone="text-red-400" sub={`${num(d.max_dd_r)}R`} />
    <Kpi testId="kpi-trades" label="Сделок" value={d.total.n.toLocaleString("ru-RU")} sub={`${d.pairs} инструментов`} />
    <Kpi testId="kpi-months" label="Месяцев в плюсе" value={`${num(d.profitable_months, 0)}%`} sub={`из ${d.months}`} tone="text-emerald-400" />
    <Kpi testId="kpi-period" label="Период" value={`${num(d.years)} г.`} sub={`${d.period[0].slice(0, 7)} — ${d.period[1].slice(0, 7)}`} />
  </div>
);

const tip = { contentStyle: { background: "#111", border: "1px solid #262626", fontFamily: "JetBrains Mono", fontSize: 12 }, labelStyle: { color: "#a3a3a3" } };

const yearTicks = (curve) => curve.filter((p, i) => i === 0 || p.t.slice(0, 4) !== curve[i - 1].t.slice(0, 4)).map((p) => p.t);

export const EquityChart = ({ d }) => (
  <div className="lg:col-span-2 bg-[#111111] border border-[#262626] p-5" data-testid="showcase-equity">
    <div className="flex items-baseline gap-3 mb-4">
      <h3 className="font-display font-bold text-lg">Кривая капитала</h3>
      <span className="text-xs text-neutral-500 font-mono">накопленный результат в R (1R = риск одной сделки)</span>
    </div>
    <div className="h-72" aria-label="Кривая капитала в R">
      <ResponsiveContainer>
        <AreaChart data={d.curve} margin={{ left: 0, right: 8, top: 8 }}>
          <defs><linearGradient id="eqFill" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="#10b981" stopOpacity={0.35} /><stop offset="100%" stopColor="#10b981" stopOpacity={0} /></linearGradient></defs>
          <CartesianGrid stroke="#1f1f1f" vertical={false} />
          <XAxis dataKey="t" ticks={yearTicks(d.curve)} tick={{ fill: "#525252", fontSize: 11 }} tickFormatter={(t) => t.slice(0, 4)} stroke="#262626" />
          <YAxis tick={{ fill: "#525252", fontSize: 11 }} stroke="#262626" width={56} domain={[(m) => Math.floor(m / 100) * 100, "auto"]} tickFormatter={(v) => `${v}R`} />
          <Tooltip {...tip} formatter={(v, k) => [`${num(v)}R`, k === "r" ? "капитал" : "просадка"]} />
          <Area type="monotone" dataKey="r" stroke="#10b981" strokeWidth={2} fill="url(#eqFill)" />
          <Area type="monotone" dataKey="dd" stroke="#ef4444" strokeWidth={1} fill="#ef4444" fillOpacity={0.12} />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  </div>
);

export const YearlyBars = ({ d }) => (
  <div className="bg-[#111111] border border-[#262626] p-5" data-testid="showcase-years">
    <h3 className="font-display font-bold text-lg mb-4">По годам</h3>
    <div className="h-56">
      <ResponsiveContainer>
        <BarChart data={d.by_year} margin={{ left: 0, right: 0, top: 8 }}>
          <XAxis dataKey="year" tick={{ fill: "#a3a3a3", fontSize: 11 }} stroke="#262626" />
          <YAxis hide />
          <Tooltip {...tip} cursor={{ fill: "#1a1a1a" }} formatter={(v) => [`${signed(v, 0, "%")}`, "доходность"]} />
          <Bar dataKey="pct" radius={[2, 2, 0, 0]}>{d.by_year.map((y) => <Cell key={y.year} fill={y.pct >= 0 ? "#10b981" : "#ef4444"} />)}</Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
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
