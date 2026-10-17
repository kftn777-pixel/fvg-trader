import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { Panel, Metric, RValue } from "@/components/Primitives";

const SRC = [["all", "Все"], ["history", "История"], ["live", "Живые"]];
const Pct = ({ v, n }) => <span className={`font-mono text-xs ${!n ? "text-neutral-600" : v >= 50 ? "text-emerald-400" : "text-red-400"}`}>{n ? `${v}%` : "—"}</span>;

const KindRow = ({ label, a, testId }) => (
  <div data-testid={testId} className="border border-[#262626] p-3">
    <div className="text-xs text-neutral-400 mb-1">{label} · {a.n}</div>
    <div className="font-mono text-xs">сценарий <Pct v={a.scen_rate} n={a.scen_hit + a.scen_fail} /> · тейк <Pct v={a.tp_rate} n={a.trades} /> · <RValue r={a.r.total_r} /></div>
  </div>
);

export const BreakoutStats = ({ tick }) => {
  const [src, setSrc] = useState("all");
  const [d, setD] = useState(null);
  useEffect(() => { api.get("/breakouts/stats", { params: { source: src } }).then((r) => setD(r.data)); }, [src, tick]);
  if (!d) return null;
  const t = d.total;
  return (
    <Panel title="Статистика пробоев" testId="breakout-stats"
      right={<div className="flex border border-[#262626]">{SRC.map(([k, l]) => (
        <button key={k} data-testid={`breakout-stats-src-${k}`} onClick={() => setSrc(k)} className={`px-3 h-7 text-xs transition-colors ${src === k ? "bg-[#3b82f6] text-white" : "text-neutral-400 hover:text-white"}`}>{l}</button>
      ))}</div>}>
      <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-3 mb-4">
        <Metric testId="bs-n" label="Пробоев" value={t.n} sub={d.since ? `с ${new Date(d.since * 1000).toLocaleDateString("ru-RU")}` : ""} />
        <Metric testId="bs-scen" label="Пошла по сценарию" value={`${t.scen_rate}%`} sub={`${t.scen_hit} / ${t.scen_hit + t.scen_fail} · 1R=ATR H4`} />
        <Metric testId="bs-trades" label="Сделок (закрыто)" value={t.trades} sub={`открыто ${t.open}`} />
        <Metric testId="bs-tp" label="Тейк до стопа" value={`${t.tp_rate}%`} sub={`${t.tp} TP / ${t.sl} SL`} />
        <Metric testId="bs-total" label="Итог" value={`${t.r.total_r}R`} tone={t.r.total_r > 0 ? "text-emerald-400" : t.r.total_r < 0 ? "text-red-400" : ""} sub={`PF ${t.r.pf} · ожид. ${t.r.expectancy}`} />
        <Metric testId="bs-entered" label="Вы вошли" value={d.entered.trades} sub={d.entered.trades ? `${d.entered.r.total_r}R · тейк ${d.entered.tp_rate}%` : "кнопка «Вошёл» в Telegram"} />
      </div>
      <div className="grid md:grid-cols-2 gap-3 mb-4">
        <KindRow testId="bs-kind-cont" label="Продолжение" a={d.by_kind.continuation} />
        <KindRow testId="bs-kind-false" label="Ложный пробой" a={d.by_kind.false_break} />
      </div>
      <div className="overflow-x-auto scroll-thin max-h-[420px]">
        <table className="w-full text-sm">
          <thead className="sticky top-0 bg-[#0f0f0f]"><tr className="text-[11px] uppercase tracking-wider text-neutral-500 text-left">
            <th className="py-1 font-normal">Инструмент</th><th className="font-normal text-right">Пробоев</th><th className="font-normal text-right">По сценарию</th>
            <th className="font-normal text-right">Сделок</th><th className="font-normal text-right">Тейк до стопа</th><th className="font-normal text-right">Ср. R</th><th className="font-normal text-right">Итог</th>
          </tr></thead>
          <tbody>{d.by_symbol.length === 0 && <tr><td colSpan={7} className="py-4 text-sm text-neutral-500" data-testid="bs-empty">Нет пробоев в этом источнике.</td></tr>}
            {d.by_symbol.map((r) => (
            <tr key={r.symbol} data-testid={`bs-row-${r.symbol}`} className="border-t border-[#1a1a1a]">
              <td className="py-1.5">{r.name}</td>
              <td className="text-right font-mono text-xs">{r.n}</td>
              <td className="text-right"><Pct v={r.scen_rate} n={r.scen_hit + r.scen_fail} /> <span className="text-[10px] text-neutral-600">{r.scen_hit}/{r.scen_hit + r.scen_fail}</span></td>
              <td className="text-right font-mono text-xs">{r.trades}</td>
              <td className="text-right"><Pct v={r.tp_rate} n={r.trades} /> <span className="text-[10px] text-neutral-600">{r.tp}/{r.trades}</span></td>
              <td className="text-right font-mono text-xs text-neutral-400">{r.r.avg_r}</td>
              <td className="text-right text-xs"><RValue r={r.r.total_r} /></td>
            </tr>
          ))}</tbody>
        </table>
      </div>
      <p className="text-[11px] text-neutral-600 mt-3">«По сценарию» — от закрытия пробойной свечи цена прошла 1R (ATR H4) в сторону сценария раньше, чем 1R против. Сделка: вход по рынку на закрытии свечи, подтвердившей первый H4 FVG; стоп за ближайшим H4 фракталом; тейк — ближайший D/W имбаланс по направлению FVG. Эти сделки считаются отдельно от основной статистики и не влияют на риск-лимиты.</p>
    </Panel>
  );
};
