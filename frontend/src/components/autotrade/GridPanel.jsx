import { useCallback, useEffect, useState } from "react";
import { Layers } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg } from "@/lib/api";
import { Switch } from "@/components/ui/switch";

const sg = (x) => `${x > 0 ? "+" : ""}${x}R`;
const usd = (v) => `${Number(v).toLocaleString("ru-RU", { maximumFractionDigits: 0 })} $`;

const Rec = ({ g }) => (
  <div className="flex flex-wrap gap-1.5" data-testid="at-grid-rec">
    {g.rec.slice(0, 40).map((p) => (
      <span key={p.pair} className="font-mono text-[11px] border border-emerald-500/30 text-emerald-300 px-2 py-0.5" title={`сетка сработала в ${p.hit} сделках`}>{p.pair} {sg(p.gain_r)}</span>
    ))}
    {!g.rec.length && <span className="text-xs text-neutral-500">Пока нет пар, где сетка дала прибавку.</span>}
  </div>
);

export const GridPanel = () => {
  const [g, setG] = useState(null);
  const load = useCallback(() => api.get("/autotrade/grid").then((r) => setG(r.data)).catch(() => {}), []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    if (!g?.job?.running) return undefined;
    const id = setTimeout(load, 6000);
    return () => clearTimeout(id);
  }, [g, load]);
  if (!g) return null;
  const save = async (patch, msg) => {
    try { await api.put("/autotrade/config", patch); toast(msg); await load(); } catch (e) { toast.error(errMsg(e)); }
  };
  return (
    <div className="space-y-2 border border-[#1f1f1f] bg-[#0d0d0d] p-3" data-testid="at-grid">
      <div className="flex flex-wrap items-center gap-4">
        <label className="flex items-center gap-2 text-sm text-white">
          <Switch data-testid="at-grid-switch" checked={g.on} onCheckedChange={(v) => save({ grid: v }, v ? "Сетка закрытия включена" : "Сетка закрытия выключена")} />
          <Layers className="w-4 h-4 text-sky-400" />Сетка закрытия
        </label>
        <label className="flex items-center gap-2 text-xs text-neutral-300">
          <Switch data-testid="at-grid-rec-switch" checked={g.rec_only} disabled={!g.on} onCheckedChange={(v) => save({ grid_rec: v }, v ? `Сетка только на рекомендуемых парах (${g.rec.length})` : "Сетка на всех парах")} />
          Только рекомендуемые пары ({g.rec.length})
        </label>
      </div>
      <p className="text-[11px] text-neutral-500">На 70% пути до тейка закрывается 70% позиции и стоп переносится в безубыток; остальные 30% — четырьмя частями по 7,5% на 77,5%, 85%, 92,5% пути и на самом тейке.
        Бэктест и «Как в автоторговле» учитывают сетку только при включённой кнопке. Рекомендуемые — пары, где сетка добавила R за весь бэктест (больше прибавка — левее).</p>
      <div className="font-mono text-xs text-neutral-300" data-testid="at-grid-stats">
        {g.job.running ? <span className="text-amber-300">Пересчитываю сделки бэктеста по свечам: {g.job.done} из {g.job.total}…</span>
          : <>По бэктесту: на всех парах {sg(g.all_gain_r)} · сработала в {g.rec.reduce((a, p) => a + p.hit, 0)} сделках на рекомендуемых{g.on ? ` · сейчас учтено ${sg(g.gain_r)}` : ""}</>}
      </div>
      {g.on && g.final_off != null && (
        <div className="font-mono text-xs text-neutral-300" data-testid="at-grid-effect">
          «Как в автоторговле»: итог <span className={g.final >= g.final_off ? "text-emerald-400" : "text-red-400"}>{usd(g.final)}</span> против {usd(g.final_off)} без сетки
          · R взятых сделок {sg(g.taken_r)} против {sg(g.taken_r_off)}
          {g.final < g.final_off && <span className="text-amber-300"> — сетка здесь уменьшает результат{g.rec_only ? "" : ", попробуйте «Только рекомендуемые пары»"}</span>}
        </div>
      )}
      <Rec g={g} />
      {g.on && g.executor === "mt5" && !g.ea_ok && <p className="text-xs text-amber-300" data-testid="at-grid-ea">Для частичного закрытия в MT5 нужен советник v6 — скачайте и скомпилируйте его заново. Старый советник закроет позицию целиком по тейку.</p>}
    </div>
  );
};
