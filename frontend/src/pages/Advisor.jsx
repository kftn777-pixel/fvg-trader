import { useCallback, useEffect, useState } from "react";
import { Loader2 } from "lucide-react";
import { api } from "@/lib/api";
import { useAuth } from "@/context/AuthContext";
import { AdvisorControls } from "@/components/advisor/AdvisorControls";
import { AdvisorFeed } from "@/components/advisor/AdvisorFeed";
import { AdvisorAccuracy } from "@/components/advisor/AdvisorAccuracy";
import { AdvisorNews } from "@/components/advisor/AdvisorNews";
import { AdvisorPositions } from "@/components/advisor/AdvisorPositions";
import { PosCards } from "@/components/advisor/PosCards";

export default function Advisor() {
  const { user } = useAuth();
  const [st, setSt] = useState(null);
  const [tick, setTick] = useState(0);
  const load = useCallback(() => api.get("/advisor").then((r) => setSt(r.data)).catch(() => setSt(false)), []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    if (!st?.running) return undefined;
    const t = setInterval(async () => {
      const r = (await api.get("/advisor")).data;
      setSt(r);
      if (!r.running) setTick((x) => x + 1);
    }, 4000);
    return () => clearInterval(t);
  }, [st?.running]);
  if (st === false || (!user && st === null)) return <p className="text-sm text-neutral-400" data-testid="advisor-guest">Войдите, чтобы включить советника по своим сделкам MT5.</p>;
  if (!st) return <div className="font-mono text-xs text-neutral-500 animate-pulse">загрузка…</div>;
  return (
    <div className="space-y-6 max-w-6xl" data-testid="advisor-page">
      <div>
        <h1 className="font-display font-black text-4xl sm:text-5xl tracking-tight">Советник</h1>
        <p className="text-sm text-neutral-400 mt-2 max-w-3xl">Каждый час, пока в MT5 есть открытые сделки, советник разбирает каждую пару: что делать с позицией и какие сценарии наиболее вероятны в ближайшие 4 часа — с учётом поведения цены сейчас, истории пары и новостей.</p>
        <div className="flex flex-wrap gap-4 mt-3 text-xs font-mono" data-testid="advisor-status">
          <span className="text-neutral-400">Открытых сделок MT5: <b className="text-white" data-testid="advisor-positions-count">{st.positions}</b></span>
          {st.market_closed && <span className="text-amber-300">рынок закрыт — сводки по расписанию на паузе</span>}
          {st.running && <span className="text-[#3b82f6] flex items-center gap-1" data-testid="advisor-running"><Loader2 className="w-3.5 h-3.5 animate-spin" />готовим сводку…</span>}
        </div>
      </div>
      <AdvisorControls st={st} setSt={setSt} />
      <PosCards st={st} setSt={setSt} />
      <AdvisorPositions tick={tick} />
      <AdvisorAccuracy tick={tick} tg={st.config.tg} />
      <AdvisorNews />
      <AdvisorFeed tick={tick} />
    </div>
  );
}
