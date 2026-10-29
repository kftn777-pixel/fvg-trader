import { useEffect, useState } from "react";
import { LineChart, Line, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid, ReferenceLine } from "recharts";
import { toast } from "sonner";
import { api, errMsg, fmtDate } from "@/lib/api";
import { Switch } from "@/components/ui/switch";

const SRC = { mt5: "со счёта MT5", manual: "вручную" };

const Num = ({ label, value, onSave, disabled, testId, src }) => {
  const [v, setV] = useState(String(value));
  useEffect(() => setV(String(value)), [value]);
  return (
    <label className="flex items-center gap-2 text-xs text-neutral-400">{label}
      <input data-testid={testId} value={v} disabled={disabled} onChange={(e) => setV(e.target.value.replace(/[^\d.]/g, ""))}
        onBlur={() => Number(v) !== value && onSave(Number(v))} onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()}
        className="w-16 h-7 bg-[#0a0a0a] border border-[#262626] px-2 font-mono text-xs text-right text-white disabled:opacity-50 focus:outline-none focus:border-[#3b82f6]" />
      <span className="text-[10px] text-neutral-600">{SRC[src]}</span>
    </label>
  );
};

const DistChart = ({ data, mc }) => (
  <div className="h-40" data-testid="atsim-margin-chart">
    <ResponsiveContainer width="100%" height="100%">
      <LineChart data={data} margin={{ left: 0, right: 8, top: 8 }}>
        <CartesianGrid stroke="#1a1a1a" vertical={false} />
        <XAxis dataKey="t" stroke="#525252" fontSize={10} tickLine={false} tickFormatter={(t) => t.slice(0, 7)} minTickGap={40} />
        <YAxis stroke="#525252" fontSize={10} tickLine={false} unit="%" domain={["auto", 100]} />
        <ReferenceLine y={0} stroke="#ef4444" strokeDasharray="4 4" label={{ value: `Margin Call ${mc}%`, fill: "#ef4444", fontSize: 10, position: "insideBottomLeft" }} />
        <Tooltip contentStyle={{ background: "#111111", border: "1px solid #262626", fontFamily: "JetBrains Mono", fontSize: 12 }}
          labelFormatter={(t) => fmtDate(t)} formatter={(v, n, p) => [`${v}% · уровень маржи ${p.payload.level}%`, "До Margin Call"]} />
        <Line type="stepAfter" dataKey="dist" stroke="#f59e0b" dot={false} strokeWidth={1.5} isAnimationActive={false} />
      </LineChart>
    </ResponsiveContainer>
  </div>
);

export const MarginBlock = ({ m, onChanged }) => {
  const cfg = m?.cfg;
  if (!cfg) return null;
  const save = async (patch) => {
    try { onChanged((await api.put("/atsim/margin", { on: cfg.on, lev: cfg.lev, mc: cfg.mc, ...patch })).data); } catch (e) { toast.error(errMsg(e)); }
  };
  const bad = m.min != null && m.min <= 0;
  return (
    <div className="border border-[#1f1f1f] bg-[#0d0d0d] p-3 space-y-2" data-testid="atsim-margin">
      <div className="flex flex-wrap items-center gap-4">
        <Switch data-testid="atsim-margin-toggle" checked={cfg.on} onCheckedChange={(on) => save({ on })} />
        <span className="text-sm text-white">Учитывать маржу (кросс-маржа)</span>
        <Num label="плечо 1:" value={cfg.lev} src={cfg.lev_src} disabled={cfg.lev_src === "mt5"} testId="atsim-margin-lev" onSave={(lev) => save({ lev })} />
        <Num label="Margin Call, %" value={cfg.mc} src={cfg.mc_src} disabled={cfg.mc_src === "mt5"} testId="atsim-margin-mc" onSave={(mc) => save({ mc })} />
      </div>
      {cfg.on && m.min != null && (
        <>
          <div className="font-mono text-xs" data-testid="atsim-margin-min">
            Минимум до Margin Call: <span className={bad ? "text-red-400 font-semibold" : m.min < 20 ? "text-amber-300 font-semibold" : "text-emerald-400 font-semibold"}>{m.min}%</span>
            <span className="text-neutral-500"> · {fmtDate(m.t)} · уровень маржи {m.level}%</span>
            {bad && <span className="block text-red-400">Плавающий убыток доходил до Margin Call — у брокера позиции начали бы закрываться принудительно.</span>}
          </div>
          <DistChart data={m.series} mc={cfg.mc} />
        </>
      )}
      <p className="text-[11px] text-neutral-600">Маржа сделки = объём (риск ÷ расстояние до стопа × цена) ÷ плечо; эквити = баланс + плавающий результат открытых сделок по закрытиям H4.
        Если после входа уровень маржи (эквити ÷ занятая маржа) оказался бы ниже Margin Call, сделка пропускается с причиной «не хватает маржи». «До Margin Call» — на сколько % может упасть эквити до уровня Margin Call.
        {cfg.lev_src === "mt5" ? " Плечо берётся со счёта MT5." : ""}</p>
    </div>
  );
};
