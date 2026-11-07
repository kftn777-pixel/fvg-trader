import { useEffect, useState } from "react";
import { api, errMsg } from "@/lib/api";
import { Sheet, SheetContent, SheetHeader, SheetTitle, SheetDescription } from "@/components/ui/sheet";
import { RValue } from "@/components/Primitives";
import { ShareTable, DrillChart, AdviceLists } from "@/components/self/TagDrillParts";
import { MfeChart } from "@/components/self/MfeChart";

const Body = ({ d }) => (
  <div className="space-y-6 mt-4">
    <div className="flex flex-wrap gap-6 text-sm font-mono" data-testid="tag-drill-summary">
      <span className="text-neutral-400">Сделок: <b className="text-white">{d.n}</b> из {d.n_all} ({Math.round((d.n / Math.max(d.n_all, 1)) * 100)}%)</span>
      <span className="text-neutral-400">Итог: <RValue r={d.total.total_r} /></span>
      <span className="text-neutral-400">Среднее: <b className="text-white">{d.total.expectancy}R</b></span>
    </div>
    {d.insights.length > 0 && <ul className="space-y-1" data-testid="tag-drill-insights">{d.insights.map((t, i) => <li key={i} className="text-sm text-amber-200/90 border-l-2 border-amber-500/40 pl-3">{t}</li>)}</ul>}
    <div className="grid lg:grid-cols-2 gap-6">
      <ShareTable title="Тип инструмента · доля в группе" rows={d.kinds} testId="tag-drill-kinds" />
      <ShareTable title="Стратегия · доля в группе" rows={d.strategies} testId="tag-drill-strategies" />
    </div>
    <p className="text-[11px] text-neutral-600 -mt-3">Серая риска на полосе — доля во всех проанализированных сделках; ×N — во сколько раз тип/стратегия встречается здесь чаще обычного.</p>
    <div>
      <div className="text-[11px] uppercase tracking-[0.15em] text-neutral-500 mb-2">Результат группы в R: столбец — тип инструмента, части — стратегии</div>
      <DrillChart chart={d.chart} keys={d.chart_keys} />
    </div>
    <MfeChart h={d.mfe_hist} />
    <AdviceLists early={d.close_earlier} stake={d.raise_stake} />
    <p className="text-[11px] text-neutral-600">Выводы считаются по всем сделкам типа × стратегии (не только этой группы, от {d.min_sample} сделок): уровень выбирается на первой половине истории и показывается, только если выигрыш сохраняется на второй. Раннее закрытие оценено по максимальному ходу в плюс (MFE) на H4 — на свечах, где были и стоп, и ход в плюс, оценка оптимистична.</p>
  </div>
);

export const TagDrill = ({ tag, source, onClose }) => {
  const [d, setD] = useState(null);
  const [err, setErr] = useState(null);
  useEffect(() => {
    if (!tag) return;
    setD(null); setErr(null);
    api.get(`/self/tag/${tag}`, { params: { source } }).then((r) => setD(r.data)).catch((e) => setErr(errMsg(e)));
  }, [tag, source]);
  return (
    <Sheet open={!!tag} onOpenChange={(o) => !o && onClose()}>
      <SheetContent side="right" className="w-full sm:max-w-5xl bg-[#0d0d0d] border-[#262626] overflow-y-auto scroll-thin" data-testid="tag-drill">
        <SheetHeader>
          <SheetTitle className="font-display text-xl" data-testid="tag-drill-title">{d?.label || "Диагноз"}</SheetTitle>
          <SheetDescription className="text-xs text-neutral-500">Структура сделок группы: типы инструментов, стратегии, результат в R и выводы</SheetDescription>
        </SheetHeader>
        {err && <p className="text-sm text-red-400 mt-4">{err}</p>}
        {!d && !err && <div className="font-mono text-xs text-neutral-500 animate-pulse mt-4">считаю…</div>}
        {d && <Body d={d} />}
      </SheetContent>
    </Sheet>
  );
};
