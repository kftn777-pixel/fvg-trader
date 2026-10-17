import { useEffect, useState } from "react";
import { Bell, BellOff, Send } from "lucide-react";
import { toast } from "sonner";
import { errMsg } from "@/lib/api";
import { api } from "@/lib/api";
import { Panel, Metric, RValue } from "@/components/Primitives";
import { BreakoutEquity } from "@/components/breakouts/BreakoutEquity";

const SRC = [["all", "Все"], ["history", "История"], ["live", "Живые"]];
const Pct = ({ v, n }) => <span className={`font-mono text-xs ${!n ? "text-neutral-600" : v >= 50 ? "text-emerald-400" : "text-red-400"}`}>{n ? `${v}%` : "—"}</span>;

const Q = {
  bad: ["плохая история", "text-red-300 border-red-500/50 bg-red-500/10"],
  few: ["мало данных", "text-neutral-500 border-neutral-700"],
  good: ["в плюсе", "text-emerald-300 border-emerald-500/40"],
};
const KindRow = ({ label, a, testId }) => (
  <div data-testid={testId} className="border border-[#262626] p-3">
    <div className="text-xs text-neutral-400 mb-1">{label} · {a.n}</div>
    <div className="font-mono text-xs">сценарий <Pct v={a.scen_rate} n={a.scen_hit + a.scen_fail} /> · тейк <Pct v={a.tp_rate} n={a.trades} /> · <RValue r={a.r.total_r} /></div>
  </div>
);

export const BreakoutStats = ({ tick, muted = [], onSave, onReload }) => {
  const [src, setSrc] = useState("all");
  const [d, setD] = useState(null);
  useEffect(() => { api.get("/breakouts/stats", { params: { source: src } }).then((r) => setD(r.data)); }, [src, tick]);
  if (!d) return null;
  const t = d.total;
  const badN = d.by_symbol.filter((r) => r.quality === "bad" && !muted.includes(r.symbol)).length;
  const toggle = (sym) => onSave({ muted: muted.includes(sym) ? muted.filter((x) => x !== sym) : [...muted, sym] });
  const muteBad = async () => {
    try { const r = await api.post("/breakouts/mute-bad", null, { params: { source: src } }); toast.success(`Без сигналов: ${r.data.muted.length} инструм.`); onReload(); } catch (e) { toast.error(errMsg(e)); }
  };
  const weekly = async () => {
    try {
      const p = await api.get("/breakouts/weekly");
      if (!window.confirm(`Отправить в Telegram?\n\n${p.data.text.replace(/<[^>]+>/g, "")}`)) return;
      await api.post("/breakouts/weekly");
      toast.success("Итог недели отправлен в Telegram");
    } catch (e) { toast.error(errMsg(e)); }
  };
  const btn = "flex items-center gap-1.5 h-8 px-3 text-xs rounded-sm border transition-colors disabled:opacity-40";
  return (
    <>
    <BreakoutEquity all={d.equity} entered={d.equity_entered} />
    <Panel title="Статистика пробоев" testId="breakout-stats"
      right={<div className="flex border border-[#262626]">{SRC.map(([k, l]) => (
        <button key={k} data-testid={`breakout-stats-src-${k}`} onClick={() => setSrc(k)} className={`px-3 h-7 text-xs transition-colors ${src === k ? "bg-[#3b82f6] text-white" : "text-neutral-400 hover:text-white"}`}>{l}</button>
      ))}</div>}>
      <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-3 mb-4">
        <Metric testId="bs-n" label={muted.length ? `Пробоев · без ${muted.length} откл.` : "Пробоев"} value={t.n} sub={d.since ? `с ${new Date(d.since * 1000).toLocaleDateString("ru-RU")}` : ""} />
        <Metric testId="bs-scen" label="Пошла по сценарию" value={`${t.scen_rate}%`} sub={`${t.scen_hit} / ${t.scen_hit + t.scen_fail} · 1R=ATR H4`} />
        <Metric testId="bs-trades" label="Сделок (закрыто)" value={t.trades} sub={`открыто ${t.open}`} />
        <Metric testId="bs-tp" label="Тейк до стопа" value={`${t.tp_rate}%`} sub={`${t.tp} TP / ${t.sl} SL`} />
        <Metric testId="bs-total" label="Итог" value={`${t.r.total_r}R`} tone={t.r.total_r > 0 ? "text-emerald-400" : t.r.total_r < 0 ? "text-red-400" : ""} sub={`PF ${t.r.pf} · ожид. ${t.r.expectancy}`} />
        <Metric testId="bs-entered" label="Вы вошли" value={d.entered.trades} sub={d.entered.trades ? `${d.entered.r.total_r}R · тейк ${d.entered.tp_rate}%` : "кнопка «Вошёл» в Telegram"} />
      </div>
      <div className="flex flex-wrap items-center gap-2 mb-4">
        <button data-testid="bs-mute-bad" disabled={!badN} onClick={muteBad} className={`${btn} border-red-500/50 text-red-300 hover:bg-red-500/10`}><BellOff className="w-3.5 h-3.5" />Отключить сигналы с плохой историей ({badN})</button>
        {muted.length > 0 && <button data-testid="bs-unmute-all" onClick={() => onSave({ muted: [] })} className={`${btn} border-[#262626] text-neutral-300 hover:border-neutral-500`}><Bell className="w-3.5 h-3.5" />Включить все ({muted.length} откл.)</button>}
        <button data-testid="bs-weekly-send" onClick={weekly} className={`${btn} border-[#262626] text-neutral-300 hover:border-neutral-500 ml-auto`}><Send className="w-3.5 h-3.5" />Итог недели в Telegram</button>
      </div>
      <div className="grid md:grid-cols-2 gap-3 mb-4">
        <KindRow testId="bs-kind-cont" label="Продолжение" a={d.by_kind.continuation} />
        <KindRow testId="bs-kind-false" label="Ложный пробой" a={d.by_kind.false_break} />
      </div>
      <div className="overflow-x-auto scroll-thin max-h-[420px]">
        <table className="w-full text-sm">
          <thead className="sticky top-0 bg-[#0f0f0f]"><tr className="text-[11px] uppercase tracking-wider text-neutral-500 text-left">
            <th className="py-1 font-normal">Инструмент</th><th className="font-normal text-right">Пробоев</th><th className="font-normal text-right">По сценарию</th>
            <th className="font-normal text-right">Сделок</th><th className="font-normal text-right">Тейк до стопа</th><th className="font-normal text-right">Ср. R</th><th className="font-normal text-right">Итог</th><th className="font-normal text-right">Сигналы</th>
          </tr></thead>
          <tbody>{d.by_symbol.length === 0 && <tr><td colSpan={8} className="py-4 text-sm text-neutral-500" data-testid="bs-empty">Нет пробоев в этом источнике.</td></tr>}
            {d.by_symbol.map((r) => (
            <tr key={r.symbol} data-testid={`bs-row-${r.symbol}`} className={`border-t border-[#1a1a1a] ${r.muted ? "opacity-40" : ""}`}>
              <td className="py-1.5">{r.name} <span data-testid={`bs-quality-${r.symbol}`} className={`ml-1 font-mono text-[9px] uppercase px-1 py-0.5 border ${Q[r.quality][1]}`}>{Q[r.quality][0]}</span></td>
              <td className="text-right font-mono text-xs">{r.n}</td>
              <td className="text-right"><Pct v={r.scen_rate} n={r.scen_hit + r.scen_fail} /> <span className="text-[10px] text-neutral-600">{r.scen_hit}/{r.scen_hit + r.scen_fail}</span></td>
              <td className="text-right font-mono text-xs">{r.trades}</td>
              <td className="text-right"><Pct v={r.tp_rate} n={r.trades} /> <span className="text-[10px] text-neutral-600">{r.tp}/{r.trades}</span></td>
              <td className="text-right font-mono text-xs text-neutral-400">{r.r.avg_r}</td>
              <td className="text-right text-xs"><RValue r={r.r.total_r} /></td>
              <td className="text-right">
                <button data-testid={`bs-mute-${r.symbol}`} onClick={() => toggle(r.symbol)} title={muted.includes(r.symbol) ? "Включить сигналы" : "Отключить сигналы"}
                  className={`inline-flex items-center gap-1 text-[11px] ${muted.includes(r.symbol) ? "text-red-400" : "text-neutral-500 hover:text-white"}`}>
                  {muted.includes(r.symbol) ? <><BellOff className="w-3.5 h-3.5" />выкл</> : <Bell className="w-3.5 h-3.5" />}
                </button>
              </td>
            </tr>
          ))}</tbody>
        </table>
      </div>
      <p className="text-[11px] text-neutral-600 mt-3">«По сценарию» — от закрытия пробойной свечи цена прошла 1R (ATR H4) в сторону сценария раньше, чем 1R против. Сделка: вход по рынку на закрытии свечи, подтвердившей первый H4 FVG; стоп за ближайшим H4 фракталом; тейк — ближайший D/W имбаланс по направлению FVG не ближе 2R (риск:прибыль минимум 1:2) (ближние пропускаются). Метка «плохая история» — от 10 закрытых сделок с отрицательным матожиданием; она же приходит в Telegram. Отключённые инструменты исключаются из итогов, кривой капитала, таблицы пробоев и сигналов Telegram (в списке — серым, можно включить обратно); фильтры самоанализа тоже применяются к статистике; итог недели — по воскресеньям в 12:00 МСК. Эти сделки считаются отдельно от основной статистики и не влияют на риск-лимиты.</p>
    </Panel>
    </>
  );
};
