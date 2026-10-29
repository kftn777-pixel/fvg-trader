import { useEffect, useRef, useState } from "react";
import { Brain } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg, fmtDate } from "@/lib/api";
import { Switch } from "@/components/ui/switch";

const ThrInput = ({ st, onSaved }) => {
  const [v, setV] = useState("");
  useEffect(() => setV(st.thr < 0 ? "" : String(Math.round(st.thr * 100))), [st.thr]);
  const save = async () => {
    const n = v === "" ? -1 : Math.max(0, Math.min(99, Number(v))) / 100;
    if (Number.isNaN(n) || n === st.thr) return;
    try { await api.put("/vision/thr/main", { thr: n }); onSaved(); toast(n < 0 ? "Порог снят — фильтр никого не отсекает" : `Порог P(тейк) ${Math.round(n * 100)}%`); } catch (e) { toast.error(errMsg(e)); }
  };
  return (
    <label className="text-xs text-neutral-400 flex items-center gap-2">порог P(тейк)
      <input data-testid="bt-vision-thr" value={v} onChange={(e) => setV(e.target.value.replace(/[^\d]/g, ""))} onBlur={save} onKeyDown={(e) => e.key === "Enter" && save()}
        placeholder="нет" className="w-14 h-7 bg-[#0a0a0a] border border-[#262626] px-2 font-mono text-xs text-right focus:outline-none focus:border-[#3b82f6]" />%
      <span className="text-neutral-600">медиана {Math.round(st.median * 100)}%</span>
    </label>
  );
};

export const BtVision = ({ onChanged }) => {
  const [st, setSt] = useState(null);
  const timer = useRef(null);
  const load = () => api.get("/vision/bt").then((r) => { setSt((p) => { if (p?.running && !r.data.running) onChanged?.(); return r.data; }); });
  useEffect(() => { load(); return () => clearInterval(timer.current); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    clearInterval(timer.current);
    if (st?.running) timer.current = setInterval(load, 4000);
  }, [st?.running]); // eslint-disable-line react-hooks/exhaustive-deps
  const toggle = async (on) => {
    try { const r = await api.put("/vision/bt", { on }); setSt(r.data); onChanged?.(); toast(on ? "Фото-фильтр ИИ учитывается в бэктесте" : "Фото-фильтр ИИ выключен в бэктесте"); } catch (e) { toast.error(errMsg(e)); }
  };
  if (!st) return null;
  return (
    <div data-testid="bt-vision" className="mt-3 border border-[#1f1f1f] bg-[#0d0d0d] p-3 space-y-2">
      <div className="flex flex-wrap items-center gap-3">
        <Switch data-testid="bt-vision-toggle" checked={st.on} onCheckedChange={toggle} disabled={!st.has_model} />
        <span className="flex items-center gap-1.5 text-sm text-white"><Brain className="w-4 h-4 text-purple-300" />Фото-анализ ИИ в расчёте бэктеста</span>
        <span className="font-mono text-[11px] text-neutral-500">{st.has_model ? `${st.arch_ru} от ${fmtDate(st.model_at)}` : "модель не обучена — обучите её в «Самоанализе»"}</span>
        {st.has_model && <ThrInput st={st} onSaved={() => { load(); onChanged?.(); }} />}
      </div>
      {st.running ? <div className="font-mono text-[11px] text-purple-300" data-testid="bt-vision-stage">{st.stage || "фото-анализ…"}</div> : st.has_model && (
        <div className="font-mono text-[11px] text-neutral-500" data-testid="bt-vision-summary">
          размечено {st.tagged}/{st.total} сделок · {st.on ? "отсекается" : "отсекалось бы"} <span className={st.on ? "text-purple-300" : ""} data-testid="bt-vision-cut">{st.cut}</span>
          {st.pairs?.length ? ` · по ${st.pairs.length} парам фото-фильтра` : " · по всем парам"}
          {st.thr < 0 && " · порог не задан — сделки не отсекаются"}
          {st.in_sample > 0 && <span className="block text-amber-300/80">из них {st.in_sample} — до {fmtDate(new Date(st.split_t * 1000).toISOString())}, на них модель обучалась: там результат с фильтром завышен</span>}
        </div>
      )}
      <p className="text-[11px] text-neutral-600">Если включено, сделки, где модель по снимку графика даёт вероятность тейка раньше стопа ниже порога, не идут в итоги бэктеста, тепловую карту и «как в автоторговле». Порог общий с живым фото-фильтром.</p>
    </div>
  );
};
