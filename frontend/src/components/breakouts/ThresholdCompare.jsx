import { useCallback, useEffect, useState } from "react";
import { Gauge } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg, fmtDate } from "@/lib/api";
import { Panel, RValue } from "@/components/Primitives";

const M = ({ m }) => (
  <div className="text-right">
    <div className="text-xs"><RValue r={m.total_r} /></div>
    <div className="font-mono text-[10px] text-neutral-500">{m.n} · {m.winrate}% · PF {m.pf}</div>
  </div>
);

export const ThresholdCompare = ({ status, onApplied }) => {
  const [d, setD] = useState(null);
  const load = useCallback(() => api.get("/breakouts/thresholds").then((r) => setD(r.data)), []);
  useEffect(() => { load(); }, [load, status?.thr_running]);
  const run = async () => {
    try { await api.post("/breakouts/thresholds/run"); toast("Сравнение порогов запущено (~3–6 мин)"); onApplied(); } catch (e) { toast.error(errMsg(e)); }
  };
  const apply = async (v) => {
    try {
      await api.put("/breakouts/config", { fvg_min_atr: v });
      await api.post("/breakouts/rebuild");
      toast.success(`Порог ${v} ATR применён, история пересчитывается`);
      onApplied();
    } catch (e) { toast.error(errMsg(e)); }
  };
  const rows = d?.rows || [];
  const best = rows.length ? rows.reduce((a, b) => (b.active_test.total_r > a.active_test.total_r ? b : a)) : null;
  return (
    <Panel title="Сравнение порогов H4 FVG после пробоя" testId="bo-thresholds"
      right={<button data-testid="bo-thresholds-run" disabled={status?.thr_running} onClick={run} className="flex items-center gap-1.5 h-8 px-3 text-xs rounded-sm bg-[#3b82f6] hover:bg-blue-500 text-white disabled:opacity-50">
        <Gauge className="w-3.5 h-3.5" />{status?.thr_running ? `Расчёт ${status.thr_done}/${status.thr_total}` : "Сравнить пороги"}</button>}>
      {!d ? <div className="text-sm text-neutral-500">Сравнение ещё не запускалось.</div> : (
        <>
          <table className="w-full text-sm">
            <thead><tr className="text-[11px] uppercase tracking-wider text-neutral-500 text-left">
              <th className="py-1 font-normal">Порог</th><th className="font-normal text-right">Пробоев с FVG</th><th className="font-normal text-right">Все инструменты</th>
              <th className="font-normal text-right">С вашими фильтрами</th><th className="font-normal text-right">Фильтры · последние 30%</th><th />
            </tr></thead>
            <tbody>{rows.map((r) => (
              <tr key={r.mult} data-testid={`bo-thr-row-${r.mult}`} className={`border-t border-[#1a1a1a] ${best?.mult === r.mult ? "bg-emerald-500/10" : ""}`}>
                <td className="py-2 font-mono">{r.mult === 0 ? "любой" : `${r.mult} ATR`}{d.current === r.mult && <span className="ml-2 text-[10px] text-[#60a5fa]">текущий</span>}</td>
                <td className="text-right font-mono text-xs">{r.fvg} / {r.events}</td>
                <td><M m={r.all} /></td><td><M m={r.active} /></td><td><M m={r.active_test} /></td>
                <td className="text-right">{d.current !== r.mult && <button data-testid={`bo-thr-apply-${r.mult}`} onClick={() => apply(r.mult)} className="text-xs text-[#60a5fa] hover:text-white">Применить</button>}</td>
              </tr>
            ))}</tbody>
          </table>
          <p className="text-[11px] text-neutral-600 mt-3">Расчёт {fmtDate(d.at)} · {d.bars} свечей H4 · отключено инструментов {d.muted}. Подсвечен порог с лучшим итогом на последних 30% истории с вашими фильтрами. «Применить» меняет порог для сканера и советника MT5 и пересчитывает историю.</p>
        </>
      )}
    </Panel>
  );
};
