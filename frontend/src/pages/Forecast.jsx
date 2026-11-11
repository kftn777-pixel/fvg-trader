import { useCallback, useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { RefreshCw, AlignLeft, ListChecks } from "lucide-react";
import { api, errMsg } from "@/lib/api";
import { PairCard } from "@/components/forecast/PairCard";
import { Accuracy } from "@/components/forecast/Accuracy";

const Seg = ({ value, set, items, testId }) => (
  <div className="flex border border-[#262626]" data-testid={testId}>
    {items.map(([k, label, I]) => (
      <button key={k} data-testid={`${testId}-${k}`} onClick={() => set(k)}
        className={`px-3 h-9 text-xs flex items-center gap-1.5 transition-colors duration-150 ${value === k ? "bg-[#3b82f6] text-white" : "text-neutral-400 hover:text-white"}`}>{I && <I className="w-3.5 h-3.5" />}{label}</button>))}
  </div>
);

export default function Forecast() {
  const [h, setH] = useState("day");
  const [bright, setBright] = useState(true);
  const [d, setD] = useState(null);
  const timer = useRef(null);
  const load = useCallback(() => api.get("/forecast", { params: { horizon: h } }).then((r) => { setD(r.data); return r.data; }), [h]);
  useEffect(() => { setD(null); load(); return () => clearInterval(timer.current); }, [load]);
  const refresh = async () => {
    try {
      await api.post("/forecast/refresh", { horizon: h });
      toast.info("Составляю прогноз…");
      clearInterval(timer.current);
      timer.current = setInterval(async () => { const x = await load(); if (!x.busy) { clearInterval(timer.current); toast.success("Прогноз обновлён"); } }, 4000);
      setD((x) => x && { ...x, busy: true });
    } catch (e) { toast.error(errMsg(e)); }
  };
  const doc = d?.doc;
  const items = doc ? [...doc.items].sort((a, b) => (!!b.open - !!a.open) || (!!b.limit - !!a.limit) || (b.traded - a.traded)) : [];
  return (
    <div className="space-y-6" data-testid="forecast-page">
      <div className="flex flex-wrap items-end gap-4">
        <div>
          <h1 className="text-4xl sm:text-5xl font-bold tracking-tight">Прогноз</h1>
          <p className="text-sm text-neutral-500 mt-1">Прогноз {h === "day" ? "на день" : "на неделю"} по парам с открытыми позициями и лимитными ордерами; если их нет — по основным парам. Без внешнего ИИ — по истории каждой пары; каждый прогноз потом проверяется.</p>
        </div>
        <div className="ml-auto flex flex-wrap items-center gap-2">
          <Seg value={h} set={setH} items={[["day", "На день"], ["week", "На неделю"]]} testId="forecast-horizon" />
          <Seg value={bright ? "bright" : "strict"} set={(k) => setBright(k === "bright")} items={[["bright", "Кратко", AlignLeft], ["strict", "Подробно", ListChecks]]} testId="forecast-style" />
          <button data-testid="forecast-refresh" disabled={d?.busy} onClick={refresh}
            className="h-9 px-3 flex items-center gap-1.5 text-xs border border-[#262626] text-neutral-300 hover:border-neutral-500 disabled:opacity-40 transition-colors duration-150">
            <RefreshCw className={`w-3.5 h-3.5 ${d?.busy ? "animate-spin" : ""}`} />Обновить</button>
        </div>
      </div>
      {!d && <div className="text-sm text-neutral-500">Загружаю…</div>}
      {d && !doc && <div className="text-sm text-neutral-500" data-testid="forecast-empty">Прогноза ещё нет — нажмите «Обновить». Каждое утро в 07:30 МСК он составляется сам и приходит в Telegram.</div>}
      {doc && (<>
        <div className="border border-[#262626] bg-[#0c0c0c] p-5" data-testid="forecast-summary">
          <div className="text-[10px] uppercase tracking-[0.2em] text-neutral-500 mb-2">{h === "day" ? "День" : "Неделя"} · {new Date(doc.date).toLocaleDateString("ru-RU")} · составлен {new Date(doc.at).toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" })} · <span data-testid="forecast-scope">{doc.scope === "all" ? "основные пары" : "позиции и лимитки"}</span></div>
          <p data-testid="forecast-summary-text" className={bright ? "text-lg text-neutral-100 leading-relaxed" : "font-mono text-sm text-neutral-300"}>{bright ? doc.summary.bright : doc.summary.strict}</p>
        </div>
        <div className="grid md:grid-cols-2 gap-4">{items.map((it, i) => <PairCard key={it.symbol} it={it} bright={bright} testId={`forecast-card-${i}`} />)}</div>
      </>)}
      {d && <Accuracy rep={d.report} horizon={h} />}
    </div>
  );
}
