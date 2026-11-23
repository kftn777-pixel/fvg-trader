import { useCallback, useEffect, useRef, useState } from "react";
import { Brain, Sparkles, Send } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg, fmtDate } from "@/lib/api";
import { SummaryMetrics, Recommendations, TagBreakdown, DimTable, TargetCompare, SkipChips } from "@/components/self/SelfAnalysisPanels";
import { PackagesPanel } from "@/components/self/PackagesPanel";
import { TagDrill } from "@/components/self/TagDrill";
import { ChartGrid } from "@/components/self/ChartGrid";
import { PostTpPanel } from "@/components/self/PostTpPanel";

const SOURCES = [["all", "Все"], ["live", "Живые"], ["backtest", "Бэктест"]];

export default function SelfAnalysis() {
  const [st, setSt] = useState(null);
  const [pkgs, setPkgs] = useState([]);
  const [source, setSource] = useState("all");
  const [tag, setTag] = useState(null);
  const [tog, setTog] = useState(null);
  const timer = useRef(null);
  const load = useCallback(() => Promise.all([api.get("/self/status"), api.get("/self/packages"), api.get("/self/toggles")]).then(([a, b, c]) => {
    setSt(a.data); setPkgs(b.data); setTog(c.data);
  }), []);
  const flip = async (url, body, msg) => {
    try { const r = await api.post(url, body); setTog(r.data); toast(msg); } catch (e) { toast.error(errMsg(e)); }
  };
  const onRec = (key, on) => flip("/self/toggles/rec", { key, on }, on ? "Совет применён — действует в живой торговле и бэктесте" : "Совет отменён, параметры возвращены");
  const onAll = (on) => flip("/self/toggles/all", { on }, on ? "Все советы применены" : "Все советы отменены");
  const onSkip = (dim, value, on) => flip("/self/toggles/leak", { dim, value, on }, on ? `${dim}: ${value} — снова торгуется` : `${dim}: ${value} — выключено в движке`);
  useEffect(() => { load(); return () => clearInterval(timer.current); }, [load]);
  const busy = st?.analysis_running || st?.optimizer?.running;
  useEffect(() => {
    clearInterval(timer.current);
    if (busy) timer.current = setInterval(load, 3000);
  }, [busy, load]);
  const post = async (url, msg, params) => {
    try { await api.post(url, null, { params }); toast(msg); setTimeout(load, 600); } catch (e) { toast.error(errMsg(e)); }
  };
  const d = st?.last;
  const opt = st?.optimizer;
  const btn = "flex items-center gap-2 h-9 px-4 text-sm rounded-sm disabled:opacity-50 transition-colors";
  return (
    <div className="space-y-6">
      <div className="flex items-end justify-between flex-wrap gap-4">
        <div>
          <h1 className="font-display font-bold tracking-tight text-3xl sm:text-4xl lg:text-5xl">Самоанализ</h1>
          <p className="text-neutral-500 text-sm mt-2">Разбор каждой закрытой сделки, поиск утечек и подбор улучшений движка с проверкой на новых данных. Анализ — каждые 6 ч, подбор — по воскресеньям 12:00 МСК с отчётом в Telegram.</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex border border-[#262626]" data-testid="self-source-tabs">
            {SOURCES.map(([k, l]) => (
              <button key={k} data-testid={`self-source-${k}`} onClick={() => setSource(k)}
                className={`px-3 h-9 text-sm transition-colors duration-150 ${source === k ? "bg-[#3b82f6] text-white" : "text-neutral-400 hover:text-white"}`}>{l}</button>
            ))}
          </div>
          <button data-testid="self-analyze-button" disabled={st?.analysis_running} onClick={() => post("/self/analyze", "Анализ запущен", { source })} className={`${btn} bg-[#3b82f6] hover:bg-blue-500 text-white`}>
            <Brain className="w-4 h-4" />{st?.analysis_running ? "Анализ…" : "Анализировать"}
          </button>
          <button data-testid="self-optimize-button" disabled={opt?.running} onClick={() => post("/self/optimize", "Подбор улучшений запущен (2–5 мин)")} className={`${btn} bg-[#a855f7] hover:bg-purple-500 text-white`}>
            <Sparkles className="w-4 h-4" />{opt?.running ? "Подбор…" : "Подобрать улучшения"}
          </button>
          <button data-testid="self-weekly-button" disabled={opt?.running} onClick={() => post("/self/weekly-now", "Недельный цикл запущен — отчёт придёт в Telegram")} className={`${btn} border border-[#262626] hover:border-neutral-500`}>
            <Send className="w-4 h-4" />Недельный отчёт
          </button>
        </div>
      </div>
      {opt?.running && (
        <div data-testid="self-optimizer-progress" className="border border-[#262626] p-3">
          <div className="font-mono text-xs text-neutral-400 mb-2">Оптимизатор: {opt.stage} · прогон {opt.done}/{opt.total}</div>
          <div className="h-1.5 bg-[#1a1a1a]"><div className="h-1.5 bg-[#a855f7] transition-[width] duration-500" style={{ width: `${(opt.done / Math.max(opt.total, 1)) * 100}%` }} /></div>
        </div>
      )}
      <div data-testid="self-last-run" className="font-mono text-[11px] text-neutral-500">
        {d ? `Последний анализ: ${fmtDate(d.at)} · источник ${SOURCES.find((x) => x[0] === d.source)?.[1] || d.source}` : "Анализ ещё не запускался"}
      </div>
      {d && (
        <>
          <SummaryMetrics d={d} />
          <div className="flex flex-wrap items-center gap-3 text-[11px] text-neutral-500 border-l-2 border-sky-500/40 pl-3" data-testid="self-toggles-note">
            Тумблеры действуют сразу в живой торговле движка; бэктест учитывает их при следующем пересчёте.
            <button data-testid="self-rerun-backtest" onClick={() => post("/backtest/run", "Бэктест запущен с текущими тумблерами")}
              className="h-7 px-3 border border-[#262626] text-neutral-300 hover:border-neutral-500 transition-colors duration-150">Пересчитать бэктест</button>
            <SkipChips skip={tog?.skip} onSkip={onSkip} />
          </div>
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <Recommendations items={d.recommendations} tog={tog} onRec={onRec} onAll={onAll} />
            <TagBreakdown tags={d.tags} n={d.total.n} onPick={setTag} />
          </div>
          <TagDrill tag={tag} source={d.source || "all"} onClose={() => setTag(null)} />
          <TargetCompare tc={d.target_compare} variants={d.variants} />
          <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
            <DimTable title={`Утечки результата · группы от ${d.leak_min} сделок`} rows={d.leaks} testId="self-leaks" minSample={d.min_sample} skip={tog?.skip_keys} onSkip={onSkip} />
            <DimTable title="Сильные стороны" rows={d.edges} testId="self-edges" minSample={d.min_sample} />
          </div>
        </>
      )}
      <PostTpPanel />
      <ChartGrid />
      <PackagesPanel items={pkgs} onDone={load} />
    </div>
  );
}
