import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import { Layers, RefreshCw, Send, Loader2 } from "lucide-react";
import { api, errMsg, fmtDate } from "@/lib/api";
import { Switch } from "@/components/ui/switch";
import { PosCardPanel } from "@/components/poscard/PosCardPanel";

/** Advisor page: Telegram position cards — on/off, the history model behind the odds, cards of the open positions. */
export const PosCards = ({ st, setSt }) => {
  const [d, setD] = useState(null);
  const [busy, setBusy] = useState("");
  const load = useCallback(() => api.get("/poscard").then((r) => setD(r.data)).catch(() => setD({ cards: [], error: true })), []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    if (!d?.job?.running) return undefined;
    const t = setInterval(load, 4000);
    return () => clearInterval(t);
  }, [d?.job?.running, load]);
  const toggle = async (v) => {
    try { setSt((await api.put("/advisor/config", { cards: v })).data); } catch (e) { toast.error(errMsg(e)); }
  };
  const run = async (what) => {
    setBusy(what);
    try {
      if (what === "rebuild") { await api.post("/poscard/rebuild"); toast("Пересчитываю историю групп — около минуты"); } else { await api.post("/poscard/send"); toast.success("Карточки обновлены в Telegram"); }
      await load();
    } catch (e) { toast.error(errMsg(e)); }
    setBusy("");
  };
  const on = st.config.cards !== false;
  return (
    <div data-testid="poscards" className={`border bg-[#0d0d0d] p-5 space-y-4 transition-colors duration-200 ${on ? "border-emerald-500/50" : "border-[#262626]"}`}>
      <div className="flex items-start gap-3">
        <Layers className={`w-5 h-5 mt-0.5 ${on ? "text-white" : "text-neutral-500"}`} />
        <div className="flex-1">
          <div className="font-semibold">Карточки позиций в Telegram</div>
          <p className="text-xs text-neutral-500 mt-1 leading-relaxed">По каждой открытой позиции MT5 / Bybit — карточка, которая обновляется раз в час: группа самоанализа, вероятность дойти до тейка и до раннего выхода, верность этих прогнозов на истории, точка выхода с доходом, точка отмены и кнопки исполнения. Экстренные сообщения (каждый тип не чаще раза в 15 минут) — важная или средняя новость через час, резкое движение (сильнее 99% часов в истории инструмента), противоположный крупный имбаланс (кнопка разворота с подтверждением).</p>
        </div>
        <Switch data-testid="poscards-toggle" checked={on} onCheckedChange={toggle} />
      </div>
      <div className="flex flex-wrap items-center gap-3 text-[11px] font-mono text-neutral-500">
        <span data-testid="poscards-model">{d?.job?.running ? `история: ${d.job.stage}` : d?.model ? `история групп: ${d.model.n} сделок · ${fmtDate(d.model.at)}` : "история групп ещё не посчитана"}</span>
        <button data-testid="poscards-rebuild" disabled={!!busy || d?.job?.running} onClick={() => run("rebuild")} className="h-8 px-3 border border-[#262626] hover:border-neutral-500 text-neutral-300 flex items-center gap-1.5 disabled:opacity-40 transition-colors duration-150">
          {busy === "rebuild" || d?.job?.running ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <RefreshCw className="w-3.5 h-3.5" />}Пересчитать историю
        </button>
        <button data-testid="poscards-send" disabled={!!busy || !on} onClick={() => run("send")} className="h-8 px-3 border border-[#262626] hover:border-neutral-500 text-neutral-300 flex items-center gap-1.5 disabled:opacity-40 transition-colors duration-150">
          {busy === "send" ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Send className="w-3.5 h-3.5" />}Обновить карточки в Telegram
        </button>
      </div>
      {d && !d.cards.length && <div data-testid="poscards-empty" className="text-xs text-neutral-500">Открытых позиций MT5 / Bybit сейчас нет — карточки появятся при открытии.</div>}
      <div className="grid xl:grid-cols-2 gap-3">
        {(d?.cards || []).map((c, i) => (c.error
          ? <div key={c.oid} className="text-xs text-red-400 border border-[#262626] p-3">{c.symbol}: {c.error}</div>
          : <PosCardPanel key={c.oid} card={c} testId={`poscard-${i}`} onChange={(nc) => setD((x) => ({ ...x, cards: x.cards.map((y) => (y.oid === nc.oid ? nc : y)) }))} />))}
      </div>
    </div>
  );
};
