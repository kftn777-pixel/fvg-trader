import { useState } from "react";
import { toast } from "sonner";
import { X } from "lucide-react";
import { api, errMsg } from "@/lib/api";
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from "@/components/ui/alert-dialog";

export const CloseTradeButton = ({ p, pending, onDone, testId }) => {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const go = async () => {
    setBusy(true);
    try {
      const r = (await api.post(`/positions/${p.kind}/${p.id}/close`)).data;
      toast.success(pending ? "Лимит снят" : `Закрыто вручную${r.manual_r != null ? `: ${r.manual_r > 0 ? "+" : ""}${r.manual_r}R` : ""}`, { description: r.broker || undefined });
      onDone?.();
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); setOpen(false); }
  };
  const what = pending ? "Снять лимит" : "Закрыть позицию";
  return (
    <span onClick={(e) => e.stopPropagation()}>
      <button data-testid={testId} disabled={busy} onClick={() => setOpen(true)} title={what}
        className="h-7 px-2 flex items-center gap-1 text-[11px] font-mono border border-[#262626] text-neutral-400 hover:border-red-500/70 hover:text-red-300 disabled:opacity-40 transition-colors duration-150">
        <X className="w-3.5 h-3.5" />{pending ? "Снять" : "Закрыть"}
      </button>
      <AlertDialog open={open} onOpenChange={setOpen}>
        <AlertDialogContent className="bg-[#111111] border-[#262626]" data-testid={`${testId}-dialog`}>
          <AlertDialogHeader>
            <AlertDialogTitle>{what} {p.symbol} · {p.strategy === "BO" ? "Пробой W" : p.strategy}?</AlertDialogTitle>
            <AlertDialogDescription>
              {p.in_broker ? (pending ? "Ордер будет снят у брокера, а в журнале лимит отменится." : "Позиция закроется у брокера по рынку, а в журнале сделка закроется по текущей цене.")
                : (pending ? "У брокера ордера нет — лимит отменится в журнале." : "У брокера позиции нет — сделка закроется в журнале по текущей цене.")}
              {!pending && " Результат сохранится с пометкой «вручную» и не войдёт в статистику стратегий."}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel data-testid={`${testId}-cancel`}>Отмена</AlertDialogCancel>
            <AlertDialogAction data-testid={`${testId}-confirm`} onClick={go} className="bg-red-600 hover:bg-red-500">{pending ? "Снять" : "Закрыть"}</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </span>
  );
};
