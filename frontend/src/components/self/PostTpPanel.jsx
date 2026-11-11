import { useCallback, useEffect, useRef, useState } from "react";
import { RefreshCw } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg, fmtDate } from "@/lib/api";
import { Panel } from "@/components/Primitives";
import { PostTpTable } from "@/components/self/PostTpTable";

const TABS = [["pairs", "По парам"], ["strategies", "По стратегиям входа"], ["combos", "Пара × стратегия"]];

/** «Самоанализ» → group «После тейка цена прошла ещё ≥1R»: per pair / strategy, 5 trading days after the take, advice hold or close. */
export const PostTpPanel = () => {
  const [d, setD] = useState(null);
  const [tab, setTab] = useState("pairs");
  const timer = useRef(null);
  const load = useCallback(() => api.get("/self/post-tp").then((r) => { setD(r.data); return r.data; }).catch(() => {}), []);
  useEffect(() => { load(); return () => clearInterval(timer.current); }, [load]);
  useEffect(() => {
    clearInterval(timer.current);
    if (d?.job?.running) timer.current = setInterval(load, 4000);
  }, [d?.job?.running, load]);
  const refresh = async () => {
    try { await api.post("/self/post-tp/refresh"); toast("Пересчёт запущен"); setTimeout(load, 800); } catch (e) { toast.error(errMsg(e)); }
  };
  const m = d?.model;
  return (
    <Panel testId="self-posttp" title="После тейка цена прошла ещё ≥1R · 5 торговых дней"
      right={<button data-testid="self-posttp-refresh" disabled={d?.job?.running} onClick={refresh}
        className="h-8 px-3 flex items-center gap-1.5 text-xs border border-[#262626] text-neutral-300 hover:border-neutral-500 disabled:opacity-40 transition-colors duration-150">
        <RefreshCw className={`w-3.5 h-3.5 ${d?.job?.running ? "animate-spin" : ""}`} />{d?.job?.running ? "Считаю…" : "Пересчитать"}</button>}>
      {!d && <div className="text-xs text-neutral-500">Загрузка…</div>}
      {d && !m && <div className="text-sm text-neutral-500" data-testid="self-posttp-empty">Считаю ход цены после каждого тейка по всей истории… {d.job?.stage}</div>}
      {m && (
        <div className="space-y-4">
          <p className="text-sm text-neutral-300 leading-relaxed border-l-2 border-sky-500/50 pl-3" data-testid="self-posttp-summary">
            Вся история ({m.all.n} сделок с тейком): {m.all.text}</p>
          <div className="flex flex-wrap items-center gap-3">
            <div className="flex border border-[#262626]" data-testid="self-posttp-tabs">
              {TABS.map(([k, l]) => (
                <button key={k} data-testid={`self-posttp-tab-${k}`} onClick={() => setTab(k)}
                  className={`px-3 h-8 text-xs transition-colors duration-150 ${tab === k ? "bg-[#3b82f6] text-white" : "text-neutral-400 hover:text-white"}`}>{l}</button>))}
            </div>
            <span className="text-[11px] text-neutral-500">Бэктест + живые сделки + пробои W · обновлено {fmtDate(m.at)} · «держать» — если удержание с целью тейк + средний ход и стопом в БУ в среднем добавляло ≥ 0.1R (от 8 сделок). Нажмите на строку — вывод.</span>
          </div>
          <PostTpTable rows={m[tab]} kind={tab} testId={`self-posttp-${tab}`} />
        </div>
      )}
    </Panel>
  );
};
