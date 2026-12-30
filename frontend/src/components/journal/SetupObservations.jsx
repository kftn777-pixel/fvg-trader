import { useEffect, useState } from "react";
import { api, fmtDate, fmtPrice, stratLabel, errMsg } from "@/lib/api";
import { useAuth } from "@/context/AuthContext";
import { Panel } from "@/components/Primitives";

export default function SetupObservations() {
  const { user } = useAuth();
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [sequence, setSequence] = useState(0);
  useEffect(() => {
    if (!user) { setData(null); setError(""); return; }
    let live = true, pending = false;
    const load = async () => {
      if (pending) return;
      pending = true;
      try {
        const r = await api.get("/engine/observations");
        if (live) { setData(r.data); setError(""); }
      } catch (e) {
        if (live) { setData(null); setError(e?.response?.status === 401 ? "Войдите для просмотра личных наблюдений" : errMsg(e)); }
      } finally { pending = false; }
    };
    load();
    const timer = setInterval(load, 15000);
    return () => { live = false; clearInterval(timer); };
  }, [sequence, user]);
  const run = data?.last;
  const scan = async () => {
    setBusy(true);
    try { await api.post("/engine/observations/scan"); setSequence(n => n + 1); }
    catch (e) { setError(errMsg(e)); }
    finally { setBusy(false); }
  };
  return <Panel title="Автопоиск FVG · наблюдения (без ордеров)" testId="setup-observations">
    {user === false && <p className="text-xs text-neutral-500">Войдите для просмотра личных наблюдений.</p>}
    {error && <p className="text-xs text-amber-400">{error}</p>}
    {data && <>
      <div className="flex flex-wrap gap-3 items-center text-xs mb-3">
        <span className={data.automatic ? "text-emerald-400" : "text-amber-400"}>{data.automatic ? "Автопоиск включён · каждые ~15 мин" : "Автопоиск выключен для текущего источника котировок/аккаунта"}</span>
        <span className="text-neutral-400">Котировки: {data.candle_source}</span>
        <button disabled={busy || run?.status === "running" || data.candle_source === "demo"} onClick={scan} className="ml-auto px-3 py-2 bg-[#3b82f6] text-white rounded-sm disabled:opacity-40">Проверить котировки сейчас</button>
      </div>
      <p className="text-xs text-neutral-300 mb-2">{run?.status === "running" ? `Сканирование начато: ${fmtDate(run.started)}` : run ? `Последний скан: ${fmtDate(run.at)} · инструментов ${run.pairs} · новых H4 ${run.checked} · без новой свечи ${run.unchanged} · ошибок ${run.errors?.length || 0} · сетапов на последних H4 ${run.setups}` : "Первый скан ещё не завершён."}</p>
      {run?.errors?.length > 0 && <details className="text-xs mb-3 text-amber-400"><summary>Нет данных / ошибки по инструментам ({run.errors.length})</summary><ul className="pt-1">{run.errors.map(r => <li key={r.symbol}>{r.symbol}: {r.error}</li>)}</ul></details>}
      <p className="text-[11px] text-neutral-500 mb-3">Только закрытые H4/D/W свечи и действующие настройки стратегий. Наблюдения не являются сделками или подтверждениями входа; не отправляются брокеру или в Telegram.</p>
      <div className="overflow-x-auto"><table className="w-full text-xs"><thead className="text-neutral-500"><tr>{["Свеча H4", "Инструмент", "Стратегия", "Напр.", "Вход", "SL", "TP", "Источник H4"].map(h => <th className="px-2 py-2 text-left whitespace-nowrap" key={h}>{h}</th>)}</tr></thead><tbody>
      {data.observations.map(r => <tr key={`${r.symbol}|${r.strategy}|${r.bar_time}|${r.direction}`} className="border-t border-neutral-800">{[fmtDate(new Date(r.bar_time).toISOString()), r.symbol, stratLabel(r.strategy), r.direction, fmtPrice(r.entry,r.symbol),fmtPrice(r.sl,r.symbol),fmtPrice(r.tp,r.symbol),r.quote_sources.H4].map((v,i)=><td key={i} className="px-2 py-2 whitespace-nowrap">{v}</td>)}</tr>)}
      </tbody></table></div>
      {!data.observations.length && <p className="text-xs text-neutral-500 mt-2">Подтверждённых наблюдений пока нет. Если все котировки недоступны, это не означает отсутствие сетапов.</p>}
    </>}
  </Panel>;
}
