import { useState } from "react";
import { toast } from "sonner";
import { X } from "lucide-react";
import { api, errMsg } from "@/lib/api";
import { ChartGridButton } from "@/components/autotrade/ChartGridButton";
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from "@/components/ui/alert-dialog";

const PARTS = [25, 50, 75];

export const PositionActions = ({ o, partialOk, onDone, compact }) => {
  const [share, setShare] = useState(null);
  const id = o.oid;
  const filled = o.status === "filled";
  const canPartial = filled && !o.bybit;
  const go = async () => {
    try {
      await api.post(`/autotrade/close/${id}`, { share });
      toast(share === 100 ? (filled ? "Команда закрыть отправлена" : "Команда снять ордер отправлена") : `Команда закрыть ${share}% отправлена — выполнится при следующем опросе советника`);
      onDone?.();
    } catch (e) { toast.error(errMsg(e)); }
    setShare(null);
  };
  const btn = "h-7 px-2 text-[11px] font-mono border border-[#262626] hover:border-red-500/70 hover:text-red-300 text-neutral-400 transition-colors duration-150 disabled:opacity-30";
  const sym = (o.symbol || "").split(":").pop();
  return (
    <div className="flex items-center gap-1" data-testid={`pos-actions-${id}`}>
      {o.source !== "test" && ["queued", "confirm", "placed", "filled"].includes(o.status) && (
        <ChartGridButton oid={id} symbol={o.app_symbol || o.symbol} disabled={o.cmd_pending} testId={`pos-cgrid-${id}`} onDone={onDone} />
      )}
      {canPartial && PARTS.map((p) => (
        <button key={p} data-testid={`pos-close-${p}-${id}`} disabled={!partialOk || o.cmd_pending} onClick={() => setShare(p)} className={btn}
          title={partialOk ? `Закрыть ${p}% позиции` : "Нужен советник MT5 v8 — скачайте обновлённый на странице «Автоторговля»"}>{p}%</button>
      ))}
      <button data-testid={`pos-close-100-${id}`} disabled={o.cmd_pending} onClick={() => setShare(100)} className={compact ? "text-neutral-500 hover:text-red-400" : btn} title={filled ? "Закрыть позицию" : "Снять ордер"}>
        {compact ? <X className="w-4 h-4" /> : filled ? "Закрыть" : "Снять"}
      </button>
      <AlertDialog open={share != null} onOpenChange={(v) => !v && setShare(null)}>
        <AlertDialogContent className="bg-[#111111] border-[#262626]" data-testid="pos-close-dialog">
          <AlertDialogHeader>
            <AlertDialogTitle>{share === 100 ? (filled ? `Закрыть позицию ${sym}?` : `Снять ордер ${sym}?`) : `Закрыть ${share}% позиции ${sym}?`}</AlertDialogTitle>
            <AlertDialogDescription>{o.direction === "long" ? "Лонг" : "Шорт"} · лот {o.lots || "—"}. {share === 100 ? "Позиция закроется по рынку." : `По рынку закроется ${share}% текущего лота, остаток останется со своим стопом и тейком.`}</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel data-testid="pos-close-cancel">Отмена</AlertDialogCancel>
            <AlertDialogAction data-testid="pos-close-confirm" onClick={go} className="bg-red-600 hover:bg-red-500">Подтвердить</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
};
