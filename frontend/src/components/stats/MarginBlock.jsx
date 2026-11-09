import { useEffect } from "react";
import { LineChart, Line, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid, ReferenceLine } from "recharts";
import { toast } from "sonner";
import { api, errMsg, fmtDate } from "@/lib/api";
import { Switch } from "@/components/ui/switch";
import { Num, GuardControls, GuardReport, PricesNote } from "@/components/stats/MarginGuard";
import { ChartBox } from "@/components/ChartBox";

const DistChart = ({ data, mc, guard }) => (
  <ChartBox className="h-40" testId="atsim-margin-chart" title="Запас до Margin Call">
    <ResponsiveContainer width="100%" height="100%">
      <LineChart data={data} margin={{ left: 0, right: 8, top: 8 }}>
        <CartesianGrid stroke="#1a1a1a" vertical={false} />
        <XAxis dataKey="t" stroke="#525252" fontSize={10} tickLine={false} tickFormatter={(t) => t.slice(0, 7)} minTickGap={40} />
        <YAxis stroke="#525252" fontSize={10} tickLine={false} unit="%" domain={["auto", 100]} />
        <ReferenceLine y={0} stroke="#ef4444" strokeDasharray="4 4" label={{ value: `Margin Call ${mc}%`, fill: "#ef4444", fontSize: 10, position: "insideBottomLeft" }} />
        {guard != null && <ReferenceLine y={guard} stroke="#22c55e" strokeDasharray="4 4" label={{ value: `защита ${guard}%`, fill: "#22c55e", fontSize: 10, position: "insideTopRight" }} />}
        <Tooltip contentStyle={{ background: "#111111", border: "1px solid #262626", fontFamily: "JetBrains Mono", fontSize: 12 }}
          labelFormatter={(t) => fmtDate(t)} formatter={(v, n, p) => [`${v}% · уровень маржи ${p.payload.level}%`, "До Margin Call"]} />
        <Line type="stepAfter" dataKey="dist" stroke="#f59e0b" dot={false} strokeWidth={1.5} isAnimationActive={false} />
      </LineChart>
    </ResponsiveContainer>
  </ChartBox>
);

const Mt5Switch = ({ cfg, save }) => (cfg.mt5_lev || cfg.mt5_mc) ? (
  <label className="flex items-center gap-2 text-xs text-neutral-400">
    <Switch data-testid="atsim-margin-mt5" checked={!cfg.manual} onCheckedChange={(v) => save({ manual: !v })} />со счёта MT5 (1:{cfg.mt5_lev ?? "—"}, MC {cfg.mt5_mc ?? "—"}%)
  </label>
) : null;

export const MarginBlock = ({ m, onChanged, onRefresh }) => {
  const cfg = m?.cfg;
  const loading = !!m?.prices?.loading;
  useEffect(() => {
    if (!loading) return undefined;
    const id = setTimeout(() => api.get("/atsim").then((r) => onRefresh?.(r.data)).catch(() => {}), 8000);
    return () => clearTimeout(id);
  }, [loading, m, onRefresh]);
  if (!cfg) return null;
  const save = async (patch) => {
    const body = { on: cfg.on, lev: cfg.lev, mc: cfg.mc, manual: cfg.manual, guard: cfg.guard, guard_pct: cfg.guard_pct, guard_mode: cfg.guard_mode, ...patch };
    try { onChanged((await api.put("/atsim/margin", body)).data); } catch (e) { toast.error(errMsg(e)); }
  };
  const bad = m.min != null && m.min <= 0;
  return (
    <div className="border border-[#1f1f1f] bg-[#0d0d0d] p-3 space-y-2" data-testid="atsim-margin">
      <div className="flex flex-wrap items-center gap-4">
        <Switch data-testid="atsim-margin-toggle" checked={cfg.on} onCheckedChange={(on) => save({ on })} />
        <span className="text-sm text-white">Учитывать маржу (кросс-маржа)</span>
        <Num label="плечо 1:" value={cfg.lev} src={cfg.lev_src} disabled={cfg.lev_src === "mt5"} testId="atsim-margin-lev" onSave={(lev) => save({ lev })} />
        <Num label="Margin Call, %" value={cfg.mc} src={cfg.mc_src} disabled={cfg.mc_src === "mt5"} testId="atsim-margin-mc" onSave={(mc) => save({ mc })} />
        <Mt5Switch cfg={cfg} save={save} />
      </div>
      {cfg.on && <GuardControls cfg={cfg} save={save} />}
      {cfg.on && m.min != null && (
        <>
          <div className="font-mono text-xs" data-testid="atsim-margin-min">
            Минимум до Margin Call: <span className={bad ? "text-red-400 font-semibold" : m.min < 20 ? "text-amber-300 font-semibold" : "text-emerald-400 font-semibold"}>{m.min}%</span>
            <span className="text-neutral-500"> · {fmtDate(m.t)} · уровень маржи {m.level}%</span>
            {bad && <span className="block text-red-400">Плавающий убыток доходил до Margin Call — у брокера позиции начали бы закрываться принудительно.</span>}
          </div>
          <DistChart data={m.series} mc={cfg.mc} guard={cfg.guard ? cfg.guard_pct : null} />
        </>
      )}
      {cfg.on && <GuardReport g={m.guard} />}
      {cfg.on && <PricesNote p={m.prices} />}
      <p className="text-[11px] text-neutral-600">Маржа сделки = объём (риск ÷ расстояние до стопа × цена) ÷ плечо; эквити = баланс + плавающий результат открытых сделок по закрытиям каждой свечи H4 (лимитка до исполнения не даёт плавающего результата).
        Если после входа уровень маржи (эквити ÷ занятая маржа) оказался бы ниже Margin Call, сделка пропускается с причиной «не хватает маржи». «До Margin Call» — на сколько % может упасть эквити до уровня Margin Call.
        Защита держит этот запас не ниже порога: «Не брать новые» пропускает сигналы, «Закрывать худшие» ещё и закрывает позиции по закрытию H4, первыми — с меньшей суммой R пары и стратегии за весь бэктест, «Заменять худшие» вдобавок закрывает худшие ради нового сигнала с лучшей статистикой.
        {cfg.lev_src === "mt5" ? " Плечо берётся со счёта MT5." : ""}</p>
    </div>
  );
};
