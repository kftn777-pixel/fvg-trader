import { Area, AreaChart, CartesianGrid, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

const money = (v) => {
  const a = Math.abs(v);
  const [d, s] = a >= 1e9 ? [1e9, " млрд"] : a >= 1e6 ? [1e6, " млн"] : a >= 1e4 ? [1e3, " тыс"] : [1, ""];
  return `${(v / d).toLocaleString("ru-RU", { maximumFractionDigits: d === 1 ? 0 : 1 })}${s} $`;
};
const pct = (v) => `${v > 0 ? "+" : ""}${Number(v).toLocaleString("ru-RU", { maximumFractionDigits: 0 })}%`;
const tip = { contentStyle: { background: "#111", border: "1px solid #262626", fontFamily: "JetBrains Mono", fontSize: 12 }, labelStyle: { color: "#a3a3a3" } };
const yearOf = (ts) => new Date(ts).getUTCFullYear();
const ticks = (c) => {
  const y0 = Number(c[0].t.slice(0, 4)) + 1, y1 = Number(c[c.length - 1].t.slice(0, 4));
  return Array.from({ length: Math.max(y1 - y0 + 1, 0) }, (_, i) => Date.UTC(y0 + i, 0, 1));
};
export const fwdTs = (d) => (d.basis?.fwd_start ? Date.parse(`${d.basis.fwd_start}T00:00:00Z`) : null);

const Stat = ({ k, v, tone = "text-white", testId }) => (
  <div data-testid={testId}><div className="text-[10px] uppercase tracking-[0.15em] text-neutral-500">{k}</div><div className={`font-mono text-lg font-bold mt-1 ${tone}`}>{v}</div></div>
);

export const BalanceChart = ({ d }) => {
  const b = d.balance;
  if (!b?.curve?.length) return null;
  const f = fwdTs(d);
  return (
    <div className="bg-[#111111] border border-[#262626] p-5" data-testid="showcase-balance">
      <div className="flex flex-wrap items-baseline gap-x-3 mb-4">
        <h3 className="font-display font-bold text-lg">Баланс со сложным процентом</h3>
        <span className="text-xs text-neutral-500 font-mono">депозит {money(b.deposit)} · риск {b.risk_pct}% от текущего баланса на сделку · логарифмическая шкала</span>
      </div>
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mb-4">
        <Stat testId="balance-final" k="Итоговый баланс" v={money(b.final)} tone="text-emerald-400" />
        <Stat testId="balance-return" k="Доходность" v={pct(b.return_pct)} tone="text-emerald-400" />
        <Stat testId="balance-dd" k="Макс. просадка" v={`−${b.max_dd_pct}%`} tone="text-red-400" />
        <Stat testId="balance-taken" k="Сделок в бэктесте" v={b.taken.toLocaleString("ru-RU")} />
      </div>
      <div className="h-72" aria-label="Баланс в долларах">
        <ResponsiveContainer>
          <AreaChart data={b.curve} margin={{ left: 0, right: 8, top: 8 }}>
            <CartesianGrid stroke="#1f1f1f" vertical={false} />
            <XAxis dataKey="ts" type="number" scale="time" domain={["dataMin", "dataMax"]} ticks={ticks(b.curve)} tickFormatter={yearOf} tick={{ fill: "#525252", fontSize: 11 }} stroke="#262626" />
            <YAxis scale="log" domain={["auto", "auto"]} allowDataOverflow tick={{ fill: "#525252", fontSize: 11 }} stroke="#262626" width={84} tickFormatter={money} />
            <Tooltip {...tip} labelFormatter={(ts) => new Date(ts).toISOString().slice(0, 10)} formatter={(v, k) => [money(v), k === "bal_fwd" ? "баланс · форвард" : "баланс"]} />
            {f && <ReferenceLine x={f} stroke="#eab308" strokeDasharray="4 4" label={{ value: "форвард", fill: "#eab308", fontSize: 11, position: "left" }} />}
            <Area type="monotone" dataKey="bal_bt" stroke="#3b82f6" strokeWidth={2} fill="#3b82f6" fillOpacity={0.12} connectNulls={false} isAnimationActive={false} />
            <Area type="monotone" dataKey="bal_fwd" stroke="#eab308" strokeWidth={2} fill="#eab308" fillOpacity={0.15} connectNulls={false} isAnimationActive={false} />
          </AreaChart>
        </ResponsiveContainer>
      </div>
      <p className="text-[11px] text-neutral-600 mt-3">Как «Как в автоторговле» в Статистике: лимиты одновременных сделок, дневной стоп, маржа, сетка закрытия{b.with_bo ? ", вместе с пробоями W" : ""}. Прибыль реинвестируется, поэтому рост ускоряется; на реальном счёте его ограничат ликвидность и объёмы брокера.</p>
    </div>
  );
};
