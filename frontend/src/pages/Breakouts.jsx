import { useCallback, useEffect, useState } from "react";
import { Radar, History } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg, fmtDate } from "@/lib/api";
import { Switch } from "@/components/ui/switch";
import { Watchlist } from "@/components/breakouts/Watchlist";
import { BreakoutTable } from "@/components/breakouts/BreakoutTable";
import { BreakoutStats } from "@/components/breakouts/BreakoutStats";
import { BreakoutAnalysis } from "@/components/breakouts/BreakoutAnalysis";

export default function Breakouts() {
  const [cfg, setCfg] = useState(null);
  const [items, setItems] = useState([]);
  const [st, setSt] = useState(null);
  const [tick, setTick] = useState(0);
  const [limit, setLimit] = useState(100);
  const load = useCallback(() => Promise.all([api.get("/breakouts/config"), api.get("/breakouts", { params: { limit } }), api.get("/breakouts/status")])
    .then(([a, b, c]) => { setCfg(a.data); setItems(b.data); setSt(c.data); setTick((x) => x + 1); }), [limit]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    if (!st?.running && !st?.rebuilding) return undefined;
    const id = setInterval(load, 3000);
    return () => clearInterval(id);
  }, [st?.running, st?.rebuilding, load]);
  const rebuild = async () => {
    try { await api.post("/breakouts/rebuild", null, { params: { bars: 3000 } }); toast("Пересчёт истории на 3000 свечей H4 запущен (~2–4 мин)"); setTimeout(load, 800); } catch (e) { toast.error(errMsg(e)); }
  };
  const save = async (patch) => {
    try { await api.put("/breakouts/config", patch); await load(); } catch (e) { toast.error(errMsg(e)); throw e; }
  };
  const scan = async () => {
    try { await api.post("/breakouts/scan"); toast("Сканирование запущено"); setTimeout(load, 800); } catch (e) { toast.error(errMsg(e)); }
  };
  if (!cfg) return null;
  return (
    <div className="space-y-6">
      <div className="flex items-end justify-between flex-wrap gap-4">
        <div>
          <h1 className="font-display font-bold tracking-tight text-3xl sm:text-4xl lg:text-5xl">Пробои</h1>
          <p className="text-neutral-500 text-sm mt-2 max-w-3xl">На закрытии каждой H4 свечи сканер проверяет все инструменты TradingView: если фитиль проколол неснятый недельный фрактал (Williams, период 2), в Telegram уходит H4 график с W/D имбалансами, фракталом, фазой рынка и сценарием. Второе фото — при первом подтверждённом H4 FVG после пробоя.</p>
        </div>
        <div className="flex items-center gap-4">
          <label className="flex items-center gap-2 text-sm text-neutral-300">
            <Switch data-testid="breakout-enabled-switch" checked={cfg.enabled} onCheckedChange={(v) => save({ enabled: v })} />Сканер включён
          </label>
          <button data-testid="breakout-rebuild-button" disabled={st?.rebuilding} onClick={rebuild} className="flex items-center gap-2 h-9 px-4 text-sm rounded-sm border border-[#262626] hover:border-neutral-500 disabled:opacity-50">
            <History className="w-4 h-4" />{st?.rebuilding ? `История ${st.rb_done}/${st.rb_total}` : "Пересчитать историю"}
          </button>
          <button data-testid="breakout-scan-button" disabled={st?.running} onClick={scan} className="flex items-center gap-2 h-9 px-4 text-sm rounded-sm bg-[#3b82f6] hover:bg-blue-500 text-white disabled:opacity-50">
            <Radar className="w-4 h-4" />{st?.running ? `Скан ${st.done}/${st.total}` : "Сканировать сейчас"}
          </button>
        </div>
      </div>
      <div data-testid="breakout-last-run" className="font-mono text-[11px] text-neutral-500">
        {st?.last ? `Последний скан: ${fmtDate(st.last.at)} · инструментов ${st.last.symbols} · отправлено ${st.last.sent}${Object.keys(st.last.errors || {}).length ? ` · ошибок ${Object.keys(st.last.errors).length}: ${Object.keys(st.last.errors).join(", ")}` : ""}` : "Сканер ещё не запускался"}
      </div>
      <BreakoutStats tick={tick} muted={cfg.muted || []} onSave={save} onReload={load} />
      <BreakoutAnalysis onChanged={load} />
      <BreakoutTable items={items} />
      {items.length >= limit && limit < 500 && (
        <button data-testid="breakout-more-button" onClick={() => setLimit((x) => Math.min(x + 200, 500))} className="w-full h-9 border border-[#262626] text-sm text-neutral-400 hover:text-white hover:border-neutral-500 transition-colors">Показать ещё</button>
      )}
      <Watchlist cfg={cfg} onSave={save} />
    </div>
  );
}
