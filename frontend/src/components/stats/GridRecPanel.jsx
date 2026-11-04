import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import { api, errMsg, fmtDate } from "@/lib/api";
import { Panel } from "@/components/Primitives";
import { Switch } from "@/components/ui/switch";

const sg = (x) => (x == null ? "—" : `${x > 0 ? "+" : ""}${x}R`);
const tone = (x) => (x == null ? "text-neutral-500" : x > 0 ? "text-emerald-400" : x < 0 ? "text-red-400" : "text-neutral-400");
const STRAT = { BO: "Пробой W" };
const PAGE = 40;

const Row = ({ r, oos, chosen, applied, onToggle, i }) => (
  <tr className="border-b border-[#1a1a1a]" data-testid={`grid-rec-row-${i}`}>
    <td className="px-2 py-1.5 font-mono text-xs font-bold">{r.pair}</td>
    <td className="px-2 py-1.5 font-mono text-xs">{STRAT[r.strategy] || r.strategy}</td>
    <td className="px-2 py-1.5 font-mono text-xs text-neutral-400">{oos ? `${r.n1} / ${r.n2}` : r.n} · {r.hit}</td>
    <td className={`px-2 py-1.5 font-mono text-xs ${tone(r.base_r)}`}>{sg(r.base_r)}</td>
    <td className={`px-2 py-1.5 font-mono text-xs ${tone(r.grid_r)}`}>{sg(r.grid_r)}</td>
    <td className="px-2 py-1.5 font-mono text-xs text-sky-300">{r.trail ? `${r.trail}R` : "—"}</td>
    <td className={`px-2 py-1.5 font-mono text-xs font-semibold ${tone(r.gain_r)}`}>{sg(r.gain_r)}</td>
    {oos && <td className={`px-2 py-1.5 font-mono text-xs font-semibold ${tone(r.gain2_r)}`} data-testid={`grid-rec-gain2-${i}`}>{sg(r.gain2_r)}</td>}
    {oos && <td className={`px-2 py-1.5 font-mono text-xs ${tone(r.income2_r)}`}>{sg(r.income2_r)}</td>}
    <td className="px-2 py-1.5"><Switch data-testid={`grid-rec-apply-${i}`} checked={chosen} onCheckedChange={(v) => onToggle([r.key], v)} /></td>
    <td className="px-2 py-1.5 font-mono text-[11px] text-neutral-500">{chosen && applied != null ? `трейлинг ${applied}R` : ""}</td>
  </tr>
);

export const GridRecPanel = ({ tick }) => {
  const [g, setG] = useState(null);
  const [all, setAll] = useState(false);
  const load = useCallback(() => api.get("/autotrade/grid").then((r) => setG(r.data)).catch(() => {}), []);
  useEffect(() => { load(); }, [load, tick]);
  useEffect(() => {
    if (!g?.job?.running) return undefined;
    const id = setTimeout(load, 8000);
    return () => clearTimeout(id);
  }, [g, load]);
  if (!g) return null;
  const act = async (fn, msg) => { try { const m = await fn(); toast(typeof msg === "function" ? msg(m) : msg); await load(); } catch (e) { toast.error(errMsg(e)); } };
  const toggle = (keys, on) => act(() => api.post("/autotrade/grid/apply", { keys, on }), on ? `Сетка применена к связкам: ${keys.length}` : `Сетка снята со связок: ${keys.length}`);
  const recKeys = g.rec.map((r) => r.key);
  const rows = all ? g.rows : g.rows.filter((r) => r.rec || g.keys.includes(r.key));
  const bad = g.oos ? g.rows.filter((r) => g.keys.includes(r.key) || !g.rec_only).filter((r) => r.gain2_r != null && r.gain2_r < 0).length : 0;
  return (
    <Panel title="Сетка и трейлинг по связкам пара × стратегия" testId="grid-rec-panel">
      <div className="space-y-3">
        <div className="flex flex-wrap items-center gap-4">
          <label className="flex items-center gap-2 text-xs text-neutral-300" title="Рекомендации подбираются по первой половине бэктеста, результат показан на второй">
            <Switch data-testid="grid-oos-switch" checked={g.oos} onCheckedChange={(v) => act(() => api.put("/autotrade/config", { grid_oos: v }), v ? "Проверка на новых данных включена" : "Проверка выключена")} />
            Проверка на новых данных
          </label>
          <button data-testid="grid-rec-apply-all" disabled={!recKeys.length} onClick={() => toggle(recKeys, true)}
            className="h-8 px-3 text-xs border border-emerald-500/40 text-emerald-300 hover:bg-emerald-500/10 disabled:opacity-40 transition-colors duration-150">Применить все рекомендуемые ({recKeys.length})</button>
          {g.oos && <button data-testid="grid-oos-drop" disabled={!bad} onClick={() => act(() => api.post("/autotrade/grid/oos-drop"), (r) => `Сетка снята со связок: ${r.data.removed.length}`)}
            className="h-8 px-3 text-xs border border-red-500/40 text-red-300 hover:bg-red-500/10 disabled:opacity-40 transition-colors duration-150">Снять сетку, где минус на 2-й половине ({bad})</button>}
          <label className="flex items-center gap-2 text-xs text-neutral-500"><Switch data-testid="grid-rec-show-all" checked={all} onCheckedChange={setAll} />Показать все связки ({g.rows.length}){!all && rows.length > PAGE ? ` · показаны лучшие ${PAGE} из ${rows.length}` : ""}</label>
        </div>
        <p className="text-[11px] text-neutral-500" data-testid="grid-rec-note">
          {g.job.running ? <span className="text-amber-300">Пересчитываю сделки бэктеста: {g.job.done} из {g.job.total}… </span> : null}
          Рекомендуемые — связки, где сетка{g.cfg.trail ? " с лучшим трейлингом" : ""} добавила R{g.oos ? ` на первой половине бэктеста (до ${fmtDate(g.mid)}); справа — результат той же настройки на второй половине` : " за весь бэктест"}.
          Переключатель справа применяет сетку к связке (и её лучший трейлинг); работает при «Только выбранные связки» в Автоторговле{g.rec_only ? "" : " — сейчас сетка включена на всех связках"}.
          {!g.cfg.trail && " Трейлинг выключен в Автоторговле — показан вариант без него."}
          {g.cfg.rr_on && ` Учтён порог: сетка только на сделках с плановым R:R меньше ${g.cfg.rr_max}R.`}
        </p>
        <div className="overflow-x-auto scroll-thin">
          <table className="w-full text-sm" data-testid="grid-rec-table">
            <thead><tr className="text-left text-[10px] uppercase tracking-[0.12em] text-neutral-500 border-b border-[#262626]">
              {["Пара", "Стратегия", g.oos ? "Сделок 1/2 · сетка" : "Сделок · сетка", "Без сетки", "С сеткой", "Лучший трейлинг", g.oos ? "Прибавка 1-я пол." : "Прибавка",
                ...(g.oos ? ["Прибавка 2-я пол.", "Доход 2-я пол."] : []), "Применить", ""].map((h) => <th key={h} className="px-2 py-2 font-medium whitespace-nowrap">{h}</th>)}
            </tr></thead>
            <tbody>{rows.slice(0, all ? rows.length : PAGE).map((r, i) => <Row key={r.key} r={r} i={i} oos={g.oos} chosen={g.keys.includes(r.key)} applied={g.trail_map[r.key]} onToggle={toggle} />)}</tbody>
          </table>
          {!rows.length && <div className="p-4 text-xs text-neutral-500" data-testid="grid-rec-empty">Нет связок, где сетка дала прибавку.</div>}
        </div>
      </div>
    </Panel>
  );
};
