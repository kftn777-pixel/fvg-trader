import { LineChart, Line, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid, Legend } from "recharts";
import { Panel } from "@/components/Primitives";
import { ChartBox } from "@/components/ChartBox";

const day = (t) => new Date(t * 1000).toLocaleDateString("ru-RU", { day: "2-digit", month: "2-digit", year: "2-digit" });

export const BreakoutEquity = ({ all, entered }) => {
  const last = (a) => (a.length ? a[a.length - 1].equity : 0);
  return (
    <Panel title="Кривая капитала · все сигналы vs ваши входы" testId="breakout-equity"
      right={<span className="font-mono text-[11px] text-neutral-400" data-testid="breakout-equity-totals">все {last(all)}R · вы {last(entered)}R ({entered.length})</span>}>
      <ChartBox className="h-72" testId="breakout-equity-chart" title="Кривая капитала · все сигналы vs ваши входы">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart margin={{ left: -10, right: 8, top: 8 }}>
            <CartesianGrid stroke="#1a1a1a" vertical={false} />
            <XAxis dataKey="t" type="number" domain={["dataMin", "dataMax"]} tickFormatter={day} stroke="#525252" fontSize={10} tickLine={false} allowDuplicatedCategory={false} minTickGap={28} />
            <YAxis stroke="#525252" fontSize={10} tickLine={false} unit="R" />
            <Tooltip contentStyle={{ background: "#111111", border: "1px solid #262626", fontFamily: "JetBrains Mono", fontSize: 12 }}
              labelFormatter={day} formatter={(v, n) => [`${v}R`, n]} />
            <Legend wrapperStyle={{ fontSize: 11 }} />
            <Line data={all} dataKey="equity" name="Все сигналы" stroke="#3b82f6" dot={false} strokeWidth={1.5} isAnimationActive={false} />
            <Line data={entered} dataKey="equity" name="Вы вошли" stroke="#c084fc" dot={entered.length < 40} strokeWidth={2} isAnimationActive={false} />
          </LineChart>
        </ResponsiveContainer>
      </ChartBox>
      {entered.length === 0 && <p className="text-[11px] text-neutral-500 mt-2" data-testid="breakout-equity-empty">Ваших входов пока нет — нажимайте «Вошёл» под фото первого H4 FVG в Telegram.</p>}
    </Panel>
  );
};
