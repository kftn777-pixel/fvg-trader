import { useCallback, useEffect, useState } from "react";
import { Ban, RotateCcw } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg, fmtDate } from "@/lib/api";
import { Panel } from "@/components/Primitives";
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from "@/components/ui/alert-dialog";

const SRC = { all: "все сделки", live: "форвард", backtest: "бэктест" };
const sg = (v) => `${v > 0 ? "+" : ""}${v}R`;
const tone = (v) => (v > 0 ? "text-emerald-400" : v < 0 ? "text-red-400" : "text-neutral-400");
const KIND = { pair: "пара", strategy: "стратегия", combo: "пара+стратегия", pairs: "пары", strategies: "стратегии", heatmap: "тепловая карта" };

const Item = ({ k, v, label }) => (
  <li className="flex justify-between gap-4 text-xs font-mono py-0.5"><span className="text-neutral-200">{label || k.replace("|", " · ")}</span>
    <span className="text-neutral-500">{v.n} сд · <span className={tone(v.total_r)}>{sg(v.total_r)}</span></span></li>
);

const Chips = ({ title, items, kind, onEnable, testId, noAll }) => (
  <div data-testid={testId}>
    <div className="flex items-center justify-between mb-1.5">
      <span className="text-[11px] uppercase tracking-[0.12em] text-neutral-500">{title} · {items.length}</span>
      {items.length > 0 && !noAll && <button data-testid={`${testId}-enable-all`} onClick={() => onEnable(kind, null)} className="text-[11px] text-[#3b82f6] hover:underline">включить всё</button>}
    </div>
    <div className="flex flex-wrap gap-1.5">
      {!items.length && <span className="text-xs text-neutral-600">—</span>}
      {items.map((x) => (
        <button key={x} data-testid={`${testId}-${x}`} onClick={() => onEnable(kind, x)} title="Включить обратно"
          className="group text-[11px] font-mono border border-[#262626] px-2 py-0.5 hover:border-emerald-500 flex items-center gap-1">
          {x.replace("|", " · ")}<RotateCcw className="w-3 h-3 text-neutral-600 group-hover:text-emerald-400" />
        </button>
      ))}
    </div>
  </div>
);

export const PrunePanel = ({ source, tick, onChanged }) => {
  const [st, setSt] = useState(null);
  const [pv, setPv] = useState(null);
  const [ask, setAsk] = useState("");
  const src = source === "demo" ? "all" : source;
  const load = useCallback(() => Promise.all([api.get("/prune/state"), api.get("/prune/preview", { params: { source: src } })])
    .then(([a, b]) => { setSt(a.data); setPv(b.data); }), [src]);
  useEffect(() => { load(); }, [load, tick]);
  const apply = async () => {
    try {
      const r = await api.post("/prune/apply", null, { params: { kind: ask, source: src } });
      const n = (r.data.disabled?.length || 0) + (r.data.blocked?.length || 0);
      toast(n ? `Отключено: ${n}` : "Нечего отключать");
      await load(); onChanged?.();
    } catch (e) { toast.error(errMsg(e)); }
  };
  const enable = async (kind, item) => {
    try { await api.post("/prune/enable", { kind, item }); toast(item ? `Включено: ${item.replace("|", " · ")}` : "Включено всё"); await load(); onChanged?.(); } catch (e) { toast.error(errMsg(e)); }
  };
  if (!st || !pv) return null;
  const P = pv.pairs;
  const S = pv.strategies;
  const btn = "flex items-center gap-2 h-9 px-3 text-xs rounded-sm border border-red-500/50 text-red-200 hover:bg-red-500/10 disabled:opacity-40";
  return (
    <Panel title={`Отключение убыточного · по источнику «${SRC[src]}» · от ${pv.min_n} сделок`} testId="prune-panel"
      right={<div className="flex gap-2">
        <button data-testid="prune-pairs-button" disabled={!P.items.length} onClick={() => setAsk("pairs")} className={btn}><Ban className="w-3.5 h-3.5" />Отключить убыточные пары ({P.items.length})</button>
        <button data-testid="prune-strategies-button" disabled={!S.disable.length && !S.block.length} onClick={() => setAsk("strategies")} className={btn}>
          <Ban className="w-3.5 h-3.5" />Отключить убыточные стратегии ({S.disable.length} + {S.block.length} связок)</button>
      </div>}>
      <div className="grid md:grid-cols-3 gap-6">
        <Chips testId="prune-off-pairs" title="Отключённые пары (движок не ищет сетапы)" items={st.disabled_pairs} kind="pair" onEnable={enable} />
        <Chips testId="prune-off-strategies" title="Выключенные стратегии" items={st.disabled_strategies} kind="strategy" onEnable={enable} />
        <div className="space-y-4">
          <Chips testId="prune-off-combos" title="Связки пара + стратегия, отключённые здесь" items={st.pruned_blocked} kind="combo" onEnable={enable} />
          <Chips testId="prune-off-combos-si" title="Заблокированы самоулучшением (по одной)" items={st.blocked.filter((x) => !st.pruned_blocked.includes(x))} kind="combo" onEnable={enable} noAll />
        </div>
      </div>
      {st.log.length > 0 && (
        <div className="mt-5">
          <div className="text-[11px] uppercase tracking-[0.12em] text-neutral-500 mb-1.5">История</div>
          <ol className="space-y-1 max-h-48 overflow-y-auto scroll-thin" data-testid="prune-log">
            {st.log.map((l, i) => (
              <li key={l.id} data-testid={`prune-log-${i}`} className="text-xs"><span className="font-mono text-neutral-500">{fmtDate(l.at)}</span> · {l.action === "disable" ? "отключено" : "включено"} ({KIND[l.kind]})
                {l.source && ` · по «${SRC[l.source]}»`}{l.gain_r != null && <> · ожид. эффект <span className={tone(l.gain_r)}>{sg(l.gain_r)}</span></>}: <span className="text-neutral-400">{l.items.map((x) => x.replace("|", " · ")).join(", ")}</span></li>
            ))}
          </ol>
        </div>
      )}
      <AlertDialog open={!!ask} onOpenChange={(o) => !o && setAsk("")}>
        <AlertDialogContent className="bg-[#0a0a0a] border-[#262626] max-w-2xl" data-testid="prune-confirm-dialog">
          <AlertDialogHeader>
            <AlertDialogTitle>{ask === "pairs" ? "Отключить убыточные пары?" : "Отключить убыточные стратегии и связки?"}</AlertDialogTitle>
            <AlertDialogDescription asChild>
              <div className="space-y-3 text-neutral-400">
                <div data-testid="prune-effect">По «{SRC[src]}»: {pv.trades} сделок, итог <span className={tone(pv.total_r)}>{sg(pv.total_r)}</span> → без отключённого
                  {" "}<span className={tone((ask === "pairs" ? P : S).after_r)}>{sg((ask === "pairs" ? P : S).after_r)}</span> (<span className="text-emerald-400">{sg((ask === "pairs" ? P : S).gain_r)}</span>)</div>
                <div className="max-h-72 overflow-y-auto scroll-thin pr-2">
                  {ask === "pairs" && <ul data-testid="prune-preview-pairs">{P.items.map((x) => <Item key={x.key} k={x.key} v={x} />)}</ul>}
                  {ask === "strategies" && <>
                    <div className="text-[11px] uppercase tracking-[0.12em] text-neutral-500 mt-1">Выключить стратегию целиком</div>
                    <ul data-testid="prune-preview-strategies">{S.disable.length ? S.disable.map((x) => <Item key={x.key} k={x.key} v={x} label={x.name} />) : <li className="text-xs">—</li>}</ul>
                    <div className="text-[11px] uppercase tracking-[0.12em] text-neutral-500 mt-3">Заблокировать на паре</div>
                    <ul data-testid="prune-preview-combos">{S.block.length ? S.block.map((x) => <Item key={x.key} k={x.key} v={x} />) : <li className="text-xs">—</li>}</ul>
                  </>}
                </div>
                <div className="text-[11px] text-neutral-600">Эффект посчитан на прошлых сделках и не гарантирует результат в будущем. Открытые сделки продолжают сопровождаться. Всё можно включить обратно.</div>
              </div>
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel data-testid="prune-cancel">Отмена</AlertDialogCancel>
            <AlertDialogAction data-testid="prune-confirm" onClick={apply} className="bg-red-600 hover:bg-red-500">Отключить</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </Panel>
  );
};
