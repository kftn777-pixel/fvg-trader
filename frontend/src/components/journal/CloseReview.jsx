import { useEffect, useState } from "react";
import { Brain, Lightbulb, RefreshCw, Check } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg, fmtDate } from "@/lib/api";

export const CloseReview = ({ t }) => {
  const [rev, setRev] = useState(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { setRev(t.close_review || null); }, [t]);
  if (t.status !== "closed") return null;
  const build = async () => {
    setBusy(true);
    try { setRev((await api.post(`/trades/${t.id}/close-review`)).data.review); } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  const apply = async () => {
    setBusy(true);
    try { await api.post(`/trades/${t.id}/advice/apply`); setRev((r) => ({ ...r, applied: true })); toast.success("Совет применён к настройкам основной стратегии"); } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  const a = rev?.advice;
  return (
    <div className="bg-[#111111] border border-[#262626] p-4 space-y-3" data-testid="close-review">
      <div className="flex items-center justify-between">
        <span className="text-[11px] uppercase tracking-[0.15em] text-neutral-500 flex items-center gap-1.5"><Brain className="w-3.5 h-3.5 text-purple-300" />Разбор закрытия</span>
        <button data-testid="close-review-build" onClick={build} disabled={busy} title="Пересобрать разбор" className="text-neutral-500 hover:text-white disabled:opacity-40"><RefreshCw className={`w-3.5 h-3.5 ${busy ? "animate-spin" : ""}`} /></button>
      </div>
      {!rev ? <button data-testid="close-review-create" onClick={build} disabled={busy} className="text-sm text-[#3b82f6] hover:underline disabled:opacity-50">{busy ? "Разбираю…" : "Сделать разбор"}</button> : (
        <>
          {rev.text ? <p className="text-sm text-neutral-200 leading-relaxed" data-testid="close-review-text">{rev.text}</p>
            : <pre className="text-xs text-neutral-400 whitespace-pre-wrap font-mono" data-testid="close-review-facts">{rev.facts}</pre>}
          {a ? (
            <div className="border-l-2 border-amber-400/70 pl-3 space-y-2" data-testid="close-review-advice">
              <div className="text-xs text-amber-200 flex items-start gap-1.5"><Lightbulb className="w-3.5 h-3.5 mt-0.5 shrink-0" />{a.text}</div>
              <div className="font-mono text-[11px] text-emerald-400" data-testid="close-review-gain">+{a.gain_r}R ≈ +{a.gain_usd} $ на бэктесте{a.checked_at ? ` · проверка ${fmtDate(a.checked_at)}` : ""}</div>
              {rev.applied ? <span className="flex items-center gap-1 text-xs text-emerald-300" data-testid="close-review-applied"><Check className="w-3.5 h-3.5" />применено</span>
                : <button data-testid="close-review-apply" onClick={apply} disabled={busy} className="h-8 px-3 text-xs bg-amber-500/90 hover:bg-amber-400 text-black disabled:opacity-50">Применить совет</button>}
            </div>
          ) : <div className="text-xs text-neutral-500" data-testid="close-review-no-advice">Улучшений, повышающих общую прибыль на бэктесте, нет.</div>}
          <div className="font-mono text-[10px] text-neutral-600">разбор от {fmtDate(rev.at)}</div>
        </>
      )}
    </div>
  );
};
