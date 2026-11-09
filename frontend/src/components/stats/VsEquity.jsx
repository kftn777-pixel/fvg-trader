import { LineChart, Line, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid, Legend } from "recharts";
import { ChartBox } from "@/components/ChartBox";

export const VS_COLORS = ["#a3a3a3", "#f59e0b", "#22c55e"];
const day = (ms) => new Date(ms).toLocaleDateString("ru-RU", { day: "2-digit", month: "2-digit", year: "2-digit" });

export const VsEquity = ({ strategies, deposit, height = 280, testId = "vs-equity" }) => {
  const lines = strategies.filter((s) => s.curve.length).map((s) => ({ name: s.name, data: [{ x: s.curve[0] ? Date.parse(s.curve[0].t) - 1 : 0, bal: deposit }, ...s.curve.map((p) => ({ x: Date.parse(p.t), bal: p.bal }))] }));
  return (
    <ChartBox testId={testId} style={{ height }} title="Кривая капитала · основная и зеркальные">
      <ResponsiveContainer width="100%" height="100%">
        <LineChart margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
          <CartesianGrid stroke="#1f1f1f" />
          <XAxis dataKey="x" type="number" domain={["dataMin", "dataMax"]} tickFormatter={day} stroke="#525252" fontSize={10} allowDuplicatedCategory={false} minTickGap={28} />
          <YAxis stroke="#525252" fontSize={10} domain={["auto", "auto"]} width={60} />
          <Tooltip labelFormatter={day} contentStyle={{ background: "#0a0a0a", border: "1px solid #262626", fontSize: 11 }} formatter={(v) => [v, "баланс"]} />
          <Legend wrapperStyle={{ fontSize: 11 }} />
          {lines.map((l, i) => <Line key={l.name} data={l.data} dataKey="bal" name={l.name} stroke={VS_COLORS[i % 3]} dot={false} strokeWidth={i ? 2 : 1.5} type="stepAfter" isAnimationActive={false} />)}
        </LineChart>
      </ResponsiveContainer>
    </ChartBox>
  );
};
