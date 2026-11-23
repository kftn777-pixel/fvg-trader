import { useCallback, useEffect, useRef, useState } from "react";
import { History, Loader2, Undo2 } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg } from "@/lib/api";
import { Metric, Panel, RValue } from "@/components/Primitives";
import { EquityChart, RHist } from "@/components/tester/ResultCharts";
import { SideTable, SliceTabs } from "@/components/tester/SliceTables";
import { TradeChart } from "@/components/tester/TradeChart";

const day = (t) => new Date(t * 1000).toLocaleDateString("ru-RU");

const Metrics = ({ m }) => (
  <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-8 gap-2" data-testid="tester-metrics">
    <Metric label="Сделок" value={m.n} testId="tester-m-n" />
    <Metric label="Винрейт" value={`${m.winrate}%`} />
    <Metric label="Итог" value={`${m.total_r > 0 ? "+" : ""}${m.total_r}R`} tone={m.total_r >= 0 ? "text-emerald-400" : "text-red-400"} testId="tester-m-total" />
    <Metric label="Ожидание" value={`${m.expectancy > 0 ? "+" : ""}${m.expectancy}R`} tone={m.expectancy >= 0 ? "text-emerald-400" : "text-red-400"} />
    <Metric label="Профит-фактор" value={m.pf} />
    <Metric label="Макс. просадка" value={`−${m.max_dd}R`} tone="text-red-300" />
    <Metric label="Убытков подряд" value={m.loss_streak} />
    <Metric label="Баров в сделке" value={m.avg_bars} />
  </div>
);

const HistoryBtn = ({ r, reload }) => {
  const act = async (on) => {
    try {
      const x = on ? await api.post(`/tester/runs/${r.id}/history`) : await api.delete(`/tester/runs/${r.id}/history`);
      toast(on ? `Добавлено в общую историю: ${x.data.added} сделок` : `Убрано из истории: ${x.data.removed}`); reload();
    } catch (e) { toast.error(errMsg(e)); }
  };
  return r.in_history ? (
    <button data-testid="tester-history-remove" onClick={() => act(false)} className="h-8 px-3 flex items-center gap-1.5 text-xs border border-[#262626] text-neutral-300 hover:border-red-500/60 transition-colors duration-150">
      <Undo2 className="w-3.5 h-3.5" />Убрать из истории ({r.history_n} · {r.history_strategy})</button>
  ) : (
    <button data-testid="tester-history-add" onClick={() => act(true)} className="h-8 px-3 flex items-center gap-1.5 text-xs bg-emerald-600 text-white hover:bg-emerald-500 transition-colors duration-150">
      <History className="w-3.5 h-3.5" />Добавить входы и выходы в общую историю</button>
  );
};

/** One test: progress → metrics, equity, R spread, strengths / weaknesses, slices, AI review, chart with trades. */
export const RunResult = ({ rid, onChange }) => {
  const [r, setR] = useState(null);
  const timer = useRef(null);
  const load = useCallback(() => api.get(`/tester/runs/${rid}`).then((x) => setR(x.data)).catch(() => {}), [rid]);
  useEffect(() => { setR(null); load(); return () => clearInterval(timer.current); }, [load]);
  const wait = r && (r.status === "running" || (r.status === "done" && !r.review && !r.review_error));
  useEffect(() => { clearInterval(timer.current); if (wait) timer.current = setInterval(load, 2500); }, [wait, load]);
  if (!r) return <div className="text-sm text-neutral-500">Загрузка теста…</div>;
  if (r.status === "running") return (
    <Panel title="Тест идёт" testId="tester-progress"><div className="flex items-center gap-3 text-sm text-neutral-300"><Loader2 className="w-4 h-4 animate-spin" />{r.stage} · {r.progress}%</div>
      <div className="h-1 bg-[#1a1a1a] mt-3"><div className="h-1 bg-[#3b82f6] transition-[width] duration-500" style={{ width: `${r.progress}%` }} /></div></Panel>);
  if (r.status === "error") return <Panel title="Тест не удался" testId="tester-run-error"><div className="text-sm text-red-400">{r.error}</div></Panel>;
  const res = r.result;
  const cov = Object.entries(res.coverage || {});
  const reload = () => { load(); onChange(); };
  return (
    <div className="space-y-4" data-testid="tester-result">
      <Metrics m={res.metrics} />
      <div className="flex flex-wrap items-center gap-3 text-[11px] text-neutral-500" data-testid="tester-coverage">
        <span>История:</span>{cov.map(([s, c]) => <span key={s} className="font-mono">{s} {c.error ? `— ${c.error}` : `${day(c.from)}–${day(c.to)} · ${c.trades} сд.${c.open ? ` (+${c.open} открыта)` : ""}`}</span>)}
        <span className="ml-auto"><HistoryBtn r={r} reload={reload} /></span>
      </div>
      <div className="grid grid-cols-1 xl:grid-cols-[2fr_1fr] gap-4">
        <EquityChart data={res.equity} start={Math.min(...cov.filter(([, c]) => c.from).map(([, c]) => c.from))} />
        <RHist h={res.hist} />
      </div>
      <Panel title="Анализ стратегии · ИИ" testId="tester-review">
        {r.review ? <div className="text-sm text-neutral-200 whitespace-pre-line leading-relaxed">{r.review.replace(/\*\*/g, "")}</div>
          : r.review_error ? <div className="text-sm text-red-400">ИИ-разбор не получился: {r.review_error}</div>
            : <div className="flex items-center gap-2 text-sm text-neutral-500"><Loader2 className="w-4 h-4 animate-spin" />ИИ пишет разбор…</div>}
      </Panel>
      <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
        <SideTable title="Сильные стороны" rows={res.strengths} testId="tester-strengths" />
        <SideTable title="Слабые стороны" rows={res.weaknesses} testId="tester-weaknesses" />
      </div>
      <SliceTabs slices={res.slices} />
      <TradeChart rid={r.id} symbols={cov.filter(([, c]) => !c.error && c.trades).map(([s]) => s)} />
    </div>
  );
};

export { RValue };
