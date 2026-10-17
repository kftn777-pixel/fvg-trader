import { useCallback, useEffect, useState } from "react";
import { Sparkles } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg } from "@/lib/api";
import { Panel } from "@/components/Primitives";
import { DimTable, Recommendations } from "@/components/self/SelfAnalysisPanels";
import { PackagesPanel } from "@/components/self/PackagesPanel";

const KIND = { continuation: "Продолжение", false_break: "Ложный пробой" };
const PH = { trend: "Тренд", correction: "Коррекция", range: "Боковик", undefined: "Не определена" };

const Filters = ({ f, muted }) => (
  <div data-testid="bo-current-filters" className="flex flex-wrap gap-2 font-mono text-[11px]">
    <span className="border border-[#262626] px-2 py-1">Типы: {f.kinds.map((k) => KIND[k]).join(", ")}</span>
    <span className="border border-[#262626] px-2 py-1">FVG по сценарию: {f.agree_only ? "только" : "любой"}</span>
    <span className="border border-[#262626] px-2 py-1">Мин. R:R: {f.min_rr}</span>
    <span className="border border-[#262626] px-2 py-1">Без фаз: {f.phases_off.map((p) => PH[p] || p).join(", ") || "—"}</span>
    <span className="border border-[#262626] px-2 py-1">Отключено инструментов: {muted.length}</span>
  </div>
);

export const BreakoutAnalysis = ({ onChanged }) => {
  const [d, setD] = useState(null);
  const [pkgs, setPkgs] = useState([]);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => Promise.all([api.get("/breakouts/analysis"), api.get("/breakouts/packages")]).then(([a, b]) => { setD(a.data); setPkgs(b.data); }), []);
  useEffect(() => { load(); }, [load]);
  const propose = async () => {
    setBusy(true);
    try {
      const r = await api.post("/breakouts/analysis/propose");
      toast(r.data.status === "proposed" ? "Пакет фильтров предложен" : `Пакет не предложен: ${r.data.reason}`);
      await load();
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  if (!d) return null;
  const done = () => { load(); onChanged(); };
  return (
    <div className="space-y-4" data-testid="bo-analysis">
      <Panel title="Самоанализ пробоев" testId="bo-analysis-head"
        right={<button data-testid="bo-propose-button" disabled={busy} onClick={propose} className="flex items-center gap-1.5 h-8 px-3 text-xs rounded-sm bg-[#a855f7] hover:bg-purple-500 text-white disabled:opacity-50"><Sparkles className="w-3.5 h-3.5" />{busy ? "Подбор…" : "Подобрать фильтры"}</button>}>
        <Filters f={d.filters} muted={d.muted} />
        <div className="font-mono text-xs text-neutral-400 mt-3" data-testid="bo-analysis-total">
          С текущими фильтрами: {d.total.n} сделок · {d.total.total_r}R · PF {d.total.pf} · ожид. {d.total.expectancy} &nbsp;|&nbsp; без фильтров: {d.all.n} сделок · {d.all.total_r}R · PF {d.all.pf}
        </div>
      </Panel>
      <Recommendations items={d.recommendations} />
      <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
        <DimTable title={`Утечки · группы от ${d.leak_min} сделок`} rows={d.leaks} testId="bo-leaks" minSample={d.min_sample} />
        <DimTable title="Сильные стороны" rows={d.edges} testId="bo-edges" minSample={d.min_sample} />
      </div>
      <PackagesPanel items={pkgs} onDone={done} base="/breakouts/packages" title="Пакеты фильтров пробоев · история и откат"
        note="Подбор фильтров (тип пробоя, FVG по сценарию, мин. R:R, фазы, отключение убыточных инструментов) идёт на первых 70% закрытых сделок; пакет предлагается, только если он лучше на последних 30%. Применение — по вашей кнопке, фильтры действуют на сигналы Telegram, статистику и кривую капитала. Откат возвращает фильтры и список отключённых инструментов к состоянию до пакета. Каждое воскресенье пакет подбирается автоматически и попадает в итог недели." />
    </div>
  );
};
