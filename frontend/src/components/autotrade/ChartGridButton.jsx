import { useState } from "react";
import { toast } from "sonner";
import { CandlestickChart } from "lucide-react";
import { api, errMsg, fmtPrice } from "@/lib/api";
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from "@/components/ui/alert-dialog";

const Plan = ({ p, sym }) => (
  <div className="space-y-3 text-sm" data-testid="cgrid-plan">
    <div className="font-mono text-xs text-neutral-400">Зона разворота по истории: <b className="text-amber-200">{p.zone[0]}–{p.zone[1]}R</b> · {p.src_ru}, {p.n_hist} сделок ·
      поправка ×{p.k} (волатильность ×{p.kv}, фаза ×{p.kp})</div>
    <table className="w-full text-xs font-mono">
      <thead><tr className="text-left text-[10px] uppercase tracking-wider text-neutral-500 border-b border-[#262626]"><th className="py-1">Часть</th><th>Уровень</th><th>Цена</th><th>Доля</th></tr></thead>
      <tbody>{p.parts.map((x, i) => (
        <tr key={i} data-testid={`cgrid-plan-part-${i}`} className="border-b border-[#1a1a1a]">
          <td className="py-1 text-neutral-400">{i + 1}{i === p.parts.length - 1 ? " · новый тейк" : ""}</td>
          <td className="text-emerald-300">+{x.r}R</td><td className="text-white">{fmtPrice(x.price, sym)}</td><td className="text-neutral-300">{x.pct}%</td>
        </tr>))}</tbody>
    </table>
    <div className="text-[11px] text-neutral-500">Прежний тейк {fmtPrice(p.tp, sym)} (R:R {p.rr.toFixed(2)}).{p.be ? " После первой части стоп — в безубыток." : ""}{p.cut ? " Лот мал для всех частей — их меньше." : ""}
      {p.price != null ? " Уровни, которые цена уже прошла, пропущены." : ""}</div>
  </div>
);

export const ChartGridButton = ({ oid, symbol, disabled, title, onDone, testId }) => {
  const [p, setP] = useState(null);
  const [busy, setBusy] = useState(false);
  const sym = (symbol || "").split(":").pop();
  const open = async (e) => {
    e.stopPropagation();
    setBusy(true);
    try { setP((await api.get(`/cgrid/preview/${oid}`)).data); } catch (er) { toast.error(errMsg(er)); } finally { setBusy(false); }
  };
  const go = async () => {
    try { const r = (await api.post(`/cgrid/apply/${oid}`)).data; toast.success("Сетка по графику выставлена", { description: r.note }); onDone?.(); } catch (er) { toast.error(errMsg(er)); }
    setP(null);
  };
  return (
    <span onClick={(e) => e.stopPropagation()}>
      <button data-testid={testId} disabled={disabled || busy} onClick={open} title={title || "Закрыть частями в зоне разворота по истории"}
        className="h-7 px-2 flex items-center gap-1 text-[11px] font-mono border border-[#262626] text-neutral-400 hover:border-amber-500/70 hover:text-amber-200 disabled:opacity-30 transition-colors duration-150">
        <CandlestickChart className="w-3.5 h-3.5" />{busy ? "…" : "По графику"}
      </button>
      <AlertDialog open={!!p} onOpenChange={(v) => !v && setP(null)}>
        <AlertDialogContent className="bg-[#111111] border-[#262626] max-w-lg" data-testid="cgrid-dialog">
          <AlertDialogHeader>
            <AlertDialogTitle>Торговать по графику · {sym}</AlertDialogTitle>
            <AlertDialogDescription>Позиция закроется частями в зоне, где похожие сделки по истории разворачивались, не дожидаясь тейка.</AlertDialogDescription>
          </AlertDialogHeader>
          {p && <Plan p={p} sym={sym} />}
          <AlertDialogFooter>
            <AlertDialogCancel data-testid="cgrid-dialog-cancel">Отмена</AlertDialogCancel>
            <AlertDialogAction data-testid="cgrid-dialog-confirm" onClick={go} className="bg-amber-500 text-black hover:bg-amber-400">Выставить</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </span>
  );
};
