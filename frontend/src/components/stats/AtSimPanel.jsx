import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { AreaChart, Area, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid } from "recharts";
import { toast } from "sonner";
import { api, errMsg, fmtDate } from "@/lib/api";
import { Panel, Metric } from "@/components/Primitives";
import { MarginBlock } from "@/components/stats/MarginBlock";
import { ChartBox } from "@/components/ChartBox";

const money = (x) => `${Number(x).toLocaleString("ru-RU", { maximumFractionDigits: 0 })} $`;
const sg = (x) => `${x > 0 ? "+" : ""}${x}R`;

const Rules = ({ r }) => (
  <div className="flex flex-wrap gap-2 text-xs" data-testid="atsim-rules">
    {[`риск ${r.risk_pct}% на сделку`, `макс. открытых ${r.max_open}`, `дневной стоп ${r.daily_loss_pct}%`, r.one_per_pair ? (r.pair_mode === "reverse" ? "одна сделка на пару · разворот" : "одна сделка на пару") : "несколько сделок на пару",
      `движок ${r.sources?.main === false ? "выкл" : "вкл"}`, `пробои W ${r.sources?.bo === false ? "выкл" : "вкл"}`].map((t) => (
      <span key={t} className="border border-[#262626] px-2 py-0.5 text-neutral-300">{t}</span>))}
    <Link to="/autotrade" className="text-[#3b82f6] hover:underline" data-testid="atsim-rules-link">изменить в «Автоторговле»</Link>
  </div>
);

const Curve = ({ data }) => (
  <ChartBox className="h-56" testId="atsim-curve" title="Бэктест как в автоторговле · депозит">
    <ResponsiveContainer width="100%" height="100%">
      <AreaChart data={data} margin={{ left: 10, right: 8, top: 8 }}>
        <CartesianGrid stroke="#1a1a1a" vertical={false} />
        <XAxis dataKey="t" stroke="#525252" fontSize={10} tickLine={false} tickFormatter={(t) => t.slice(0, 7)} minTickGap={40} />
        <YAxis stroke="#525252" fontSize={10} tickLine={false} tickFormatter={(v) => `${Math.round(v / 1000)}k`} />
        <Tooltip contentStyle={{ background: "#111111", border: "1px solid #262626", fontFamily: "JetBrains Mono", fontSize: 12 }}
          labelFormatter={(t) => fmtDate(t)} formatter={(v) => [money(v), "Депозит"]} />
        <Area type="monotone" dataKey="bal" stroke="#22c55e" fill="#22c55e22" strokeWidth={1.5} isAnimationActive={false} />
      </AreaChart>
    </ResponsiveContainer>
  </ChartBox>
);

const Reasons = ({ d }) => (
  <table className="w-full text-xs" data-testid="atsim-reasons">
    <thead><tr className="text-[10px] uppercase tracking-wider text-neutral-500 text-left"><th className="pb-1 font-medium">Почему пропущено</th><th className="pb-1 font-medium">Сигналов</th><th className="pb-1 font-medium">R этих сигналов</th></tr></thead>
    <tbody>{Object.entries(d.reasons).filter(([, v]) => v.n).map(([k, v]) => (
      <tr key={k} className="border-t border-[#1a1a1a]" data-testid={`atsim-reason-${k}`}>
        <td className="py-1">{v.label}</td><td className="font-mono">{v.n}</td><td className={`font-mono ${v.r > 0 ? "text-emerald-400" : v.r < 0 ? "text-red-400" : ""}`}>{sg(v.r)}</td>
      </tr>))}</tbody>
  </table>
);

const Skipped = ({ rows }) => {
  const [open, setOpen] = useState(false);
  return (
    <div>
      <button data-testid="atsim-skipped-toggle" onClick={() => setOpen(!open)} className="text-xs text-[#3b82f6] hover:underline">{open ? "Скрыть пропущенные" : `Показать пропущенные (последние ${rows.length})`}</button>
      {open && <div className="overflow-x-auto scroll-thin max-h-80 mt-2">
        <table className="w-full text-xs" data-testid="atsim-skipped">
          <thead><tr className="text-[10px] uppercase tracking-wider text-neutral-500 text-left">{["Сигнал", "Источник", "Инструмент", "Сторона", "R", "Причина"].map((h) => <th key={h} className="pb-1 font-medium">{h}</th>)}</tr></thead>
          <tbody>{rows.map((x) => (
            <tr key={`${x.src}-${x.id}`} className="border-t border-[#1a1a1a]">
              <td className="py-1 font-mono">{fmtDate(x.t)}</td><td>{x.src_ru} · {x.kind}</td><td className="font-mono">{x.symbol}</td>
              <td className={x.dir === "long" ? "text-emerald-400" : "text-red-400"}>{x.dir.toUpperCase()}</td>
              <td className={`font-mono ${x.r > 0 ? "text-emerald-400" : x.r < 0 ? "text-red-400" : ""}`}>{sg(x.r)}</td><td className="text-amber-300">{x.reason_ru}</td>
            </tr>))}</tbody>
        </table>
      </div>}
    </div>
  );
};

export const AtSimPanel = ({ tick, onDeposit }) => {
  const [d, setD] = useState(null);
  const [dep, setDep] = useState("");
  useEffect(() => { api.get("/atsim").then((r) => { setD(r.data); setDep(String(r.data.deposit)); }).catch((e) => toast.error(errMsg(e))); }, [tick]);
  const save = async () => {
    const v = Number(dep);
    if (!v || v === d.deposit) return;
    try { const r = await api.put("/atsim", { deposit: v }); setD(r.data); toast.success(`Депозит бэктеста: ${money(v)}`); onDeposit?.(); } catch (e) { toast.error(errMsg(e)); }
  };
  if (!d) return null;
  const m = d.metrics;
  return (
    <Panel title="Бэктест как в автоторговле · движок и пробои W" testId="atsim-panel">
      <div className="space-y-4">
        <Rules r={d.rules} />
        <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-3">
          <label className="flex flex-col gap-1 text-xs text-neutral-500">Стартовый депозит, $
            <input data-testid="atsim-deposit" type="number" min="100" value={dep} onChange={(e) => setDep(e.target.value)} onBlur={save} onKeyDown={(e) => e.key === "Enter" && save()}
              className="h-9 bg-[#0a0a0a] border border-[#262626] px-2 font-mono text-sm text-white focus:border-[#3b82f6] outline-none" />
          </label>
          <Metric testId="atsim-final" label="Итоговый депозит" value={money(d.final)} sub={`${d.return_pct > 0 ? "+" : ""}${d.return_pct}%`} tone={d.return_pct >= 0 ? "text-emerald-400" : "text-red-400"} />
          <Metric testId="atsim-dd" label="Макс. просадка" value={`−${d.max_dd_pct}%`} sub={`худший день ${money(d.worst_day)}`} tone="text-red-400" />
          <Metric testId="atsim-taken" label="Взято сигналов" value={`${d.taken} из ${d.signals}`} sub={`пропущено ${d.skipped_n}${d.reversed ? ` · развороты ${d.reversed}` : ""}`} />
          <Metric testId="atsim-r" label="R взятых" value={sg(m.total_r)} sub={`все сигналы ${sg(d.all_metrics.total_r)}`} tone={m.total_r >= 0 ? "text-emerald-400" : "text-red-400"} />
          <Metric testId="atsim-wr" label="Винрейт · PF взятых" value={`${m.winrate}% · ${m.pf}`} sub={`движок ${sg(d.by_src.main.taken.total_r)} · пробои ${sg(d.by_src.bo.taken.total_r)}`} />
        </div>
        <Curve data={d.curve} />
        <MarginBlock m={d.margin} onChanged={(nd) => { setD(nd); onDeposit?.(); }} onRefresh={setD} />
        <Reasons d={d} />
        <Skipped rows={d.skipped} />
        <p className="text-[11px] text-neutral-600">Сигналы бэктеста движка и истории пробоев W идут по времени через ваши текущие правила автоторговли: каждая сделка рискует указанным % от текущего депозита,
          ордер занимает место с закрытия сигнальной свечи до закрытия свечи выхода (лимитка в ожидании тоже считается открытой). Дневной стоп считается по закрытым сделкам с 00:00 МСК.
          В полуавтомате считается, что по каждому сигналу нажато «Вошёл». Период: {d.period ? `${fmtDate(d.period[0])} — ${fmtDate(d.period[1])}` : "—"}.</p>
      </div>
    </Panel>
  );
};
