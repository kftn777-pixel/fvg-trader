import { Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Panel } from "@/components/Primitives";

const tip = { contentStyle: { background: "#0a0a0a", border: "1px solid #262626", fontSize: 12 }, labelStyle: { color: "#a3a3a3" } };
const d = (t) => new Date(t * 1000).toLocaleDateString("ru-RU", { month: "2-digit", year: "2-digit" });

export const EquityChart = ({ data, start }) => {
  const pts = data.length ? [{ t: Math.min(start || data[0].t, data[0].t), r: 0 }, ...data] : [];
  return (
  <Panel title="Кривая результата, R" testId="tester-equity">
    <div className="h-64">
      <ResponsiveContainer>
        <AreaChart data={pts} margin={{ left: -10, right: 8, top: 8 }}>
          <defs><linearGradient id="eqg" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="#3b82f6" stopOpacity={0.35} /><stop offset="100%" stopColor="#3b82f6" stopOpacity={0} /></linearGradient></defs>
          <CartesianGrid stroke="#1a1a1a" vertical={false} />
          <XAxis dataKey="t" type="number" scale="time" domain={["dataMin", "dataMax"]} tickFormatter={d} stroke="#525252" fontSize={11} minTickGap={50} />
          <YAxis stroke="#525252" fontSize={11} />
          <ReferenceLine y={0} stroke="#404040" />
          <Tooltip {...tip} labelFormatter={(t) => new Date(t * 1000).toLocaleDateString("ru-RU")} formatter={(v) => [`${v}R`, "итог"]} />
          <Area type="stepAfter" dataKey="r" stroke="#3b82f6" strokeWidth={2} fill="url(#eqg)" isAnimationActive={false} />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  </Panel>
  );
};

export const RHist = ({ h }) => {
  const data = (h.counts || []).map((n, i) => ({ r: h.from + i * h.step, n }));
  return (
    <Panel title="Распределение результатов, R" testId="tester-hist">
      <div className="h-64">
        <ResponsiveContainer>
          <BarChart data={data} margin={{ left: -20, right: 4, top: 8 }}>
            <CartesianGrid stroke="#1a1a1a" vertical={false} />
            <XAxis dataKey="r" stroke="#525252" fontSize={10} tickFormatter={(v) => (Number.isInteger(v) ? v : "")} />
            <YAxis stroke="#525252" fontSize={11} allowDecimals={false} />
            <Tooltip {...tip} labelFormatter={(v) => `${v}…${v + h.step}R`} formatter={(v) => [v, "сделок"]} />
            <Bar dataKey="n" isAnimationActive={false}>{data.map((x) => <Cell key={x.r} fill={x.r < 0 ? "#ef4444" : "#22c55e"} />)}</Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
    </Panel>
  );
};
