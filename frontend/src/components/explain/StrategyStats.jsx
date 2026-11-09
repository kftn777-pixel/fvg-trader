import { Area, AreaChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { RValue } from "@/components/Primitives";
import { ChartBox } from "@/components/ChartBox";

const OUT = { tp: ["тейк", "#10b981"], sl: ["стоп", "#ef4444"], be: ["безубыток", "#a3a3a3"], timeout: ["по времени", "#eab308"], rule_exit: ["по правилу", "#a855f7"], other: ["прочее", "#525252"] };

const Outcomes = ({ o, testId }) => {
  const tot = Object.values(o).reduce((a, b) => a + b, 0) || 1;
  return (
    <div data-testid={testId}>
      <div className="flex h-2.5 w-full overflow-hidden">{Object.entries(o).map(([k, v]) => <div key={k} style={{ width: `${(v / tot) * 100}%`, background: (OUT[k] || OUT.other)[1] }} title={`${(OUT[k] || OUT.other)[0]}: ${v}`} />)}</div>
      <div className="flex flex-wrap gap-x-3 mt-1 text-[10px] font-mono text-neutral-500">{Object.entries(o).map(([k, v]) => <span key={k}><span style={{ color: (OUT[k] || OUT.other)[1] }}>■</span> {(OUT[k] || OUT.other)[0]} {Math.round((v / tot) * 100)}%</span>)}</div>
    </div>
  );
};

export const StrategyStats = ({ st, k }) => {
  if (!st?.m) return <div className="text-xs text-neutral-600">в истории нет сделок</div>;
  const up = (st.curve.at(-1)?.r || 0) >= 0;
  return (
    <div className="space-y-3" data-testid={`about-stats-${k}`}>
      <div className="grid grid-cols-4 gap-2 font-mono">
        {[["сделок", st.m.n], ["винрейт", `${st.m.winrate}%`], ["итог", <RValue key="r" r={st.m.total_r} />], ["PF", st.m.pf ?? "—"]].map(([a, b]) => (
          <div key={a}><div className="text-[9px] uppercase tracking-[0.14em] text-neutral-500">{a}</div><div className="text-sm text-white font-bold">{b}</div></div>
        ))}
      </div>
      <ChartBox className="h-16" testId={`about-curve-${k}`} title={`Кривая R стратегии ${k}`}>
        {(full) => (
          <ResponsiveContainer>
            <AreaChart data={st.curve} margin={{ top: 2, bottom: 0, left: 0, right: 0 }}>
              <YAxis hide={!full} domain={["auto", "auto"]} stroke="#525252" fontSize={11} tickFormatter={(v) => `${v}R`} />
              {full && <XAxis dataKey={(_, i) => i} hide />}
              <Tooltip contentStyle={{ background: "#111", border: "1px solid #262626", fontSize: 11 }} formatter={(v) => [`${v}R`, "накоплено"]} labelFormatter={(i) => `сделка ${i}`} />
              <Area type="monotone" dataKey="r" stroke={up ? "#10b981" : "#ef4444"} fill={up ? "#10b981" : "#ef4444"} fillOpacity={0.15} strokeWidth={1.5} isAnimationActive={false} />
            </AreaChart>
          </ResponsiveContainer>
        )}
      </ChartBox>
      <Outcomes o={st.outcomes} testId={`about-outcomes-${k}`} />
    </div>
  );
};
