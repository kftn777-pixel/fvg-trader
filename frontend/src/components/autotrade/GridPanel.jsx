import { useCallback, useEffect, useRef, useState } from "react";
import { Layers } from "lucide-react";
import { Link } from "react-router-dom";
import { toast } from "sonner";
import { api, errMsg } from "@/lib/api";
import { Switch } from "@/components/ui/switch";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { AutoGrid } from "@/components/autotrade/AutoGrid";

const sg = (x) => `${x > 0 ? "+" : ""}${x}R`;
const usd = (v) => `${Number(v).toLocaleString("ru-RU", { maximumFractionDigits: 0 })} $`;
const FIELDS = [["first_pct", "Доля первой части, %", 5, 100], ["first_at", "Уровень первой части, % пути до тейка", 10, 100],
  ["steps", "Шагов для остатка", 1, 10], ["far", "Дальняя цель, % пути до тейка", 10, 300]];

const Params = ({ g, f, setF, onSave }) => {
  const dirty = FIELDS.some(([k]) => Number(f[k]) !== Number(g.cfg[k]));
  return (
    <div className="flex flex-wrap items-end gap-3" data-testid="at-grid-params">
      {FIELDS.map(([k, label, mn, mx]) => (
        <label key={k} className="text-[11px] text-neutral-500 flex flex-col gap-1">{label}
          <input data-testid={`at-grid-${k}`} type="number" min={mn} max={mx} step={k === "steps" ? 1 : 0.5} value={f[k]}
            onChange={(e) => setF({ ...f, [k]: e.target.value })}
            className="w-28 h-8 bg-[#0a0a0a] border border-[#262626] px-2 font-mono text-xs text-white focus:border-sky-500 outline-none" />
        </label>
      ))}
      <button data-testid="at-grid-params-save" disabled={!dirty} onClick={() => onSave({ ...g.cfg, ...Object.fromEntries(FIELDS.map(([k]) => [k, Number(f[k])])) })}
        className="h-8 px-3 text-xs border border-sky-500/50 text-sky-300 hover:bg-sky-500/10 disabled:opacity-40 transition-colors duration-150">Сохранить уровни</button>
    </div>
  );
};

const Stops = ({ g, f, onSave }) => (
  <div className="flex flex-wrap items-center gap-5">
    <label className="flex items-center gap-2 text-xs text-neutral-300">
      <Switch data-testid="at-grid-be-switch" checked={g.cfg.be} onCheckedChange={(v) => onSave({ ...f, be: v })} />Безубыток после первой части
    </label>
    <label className="flex items-center gap-2 text-xs text-neutral-300">
      <Switch data-testid="at-grid-trail-switch" checked={g.cfg.trail} onCheckedChange={(v) => onSave({ ...f, trail: v })} />Трейлинг-стоп после первой части
    </label>
    {g.cfg.trail && (
      <label className="flex items-center gap-2 text-xs text-neutral-500">дистанция по умолчанию
        <Select value={String(g.cfg.trail_r)} onValueChange={(v) => onSave({ ...f, trail_r: Number(v) })}>
          <SelectTrigger data-testid="at-grid-trail-r" className="w-24 h-8 text-xs font-mono"><SelectValue /></SelectTrigger>
          <SelectContent className="bg-[#111111]">{g.trails.map((t) => <SelectItem key={t} value={String(t)} className="text-xs font-mono">{t}R</SelectItem>)}</SelectContent>
        </Select>
      </label>
    )}
  </div>
);

const RrLimit = ({ g, f, setF, onSave }) => {
  const changed = Number(f.rr_max) !== Number(g.cfg.rr_max);
  const commit = () => changed && Number(f.rr_max) > 0 && onSave({ ...f, rr_max: Number(f.rr_max) });
  return (
    <div className="flex flex-wrap items-center gap-2 text-xs text-neutral-300" data-testid="at-grid-rr">
      <Switch data-testid="at-grid-rr-switch" checked={g.cfg.rr_on} onCheckedChange={(v) => onSave({ ...f, rr_on: v, rr_max: Number(f.rr_max) })} />
      Сетка только на сделках с плановым R:R меньше
      <input data-testid="at-grid-rr-max" type="number" min={0.3} max={50} step={0.1} value={f.rr_max}
        onChange={(e) => setF({ ...f, rr_max: e.target.value })} onBlur={commit} onKeyDown={(e) => e.key === "Enter" && commit()}
        className="w-20 h-8 bg-[#0a0a0a] border border-[#262626] px-2 font-mono text-xs text-white focus:border-sky-500 outline-none" />R
      <span className="text-neutral-500">— сделки с R:R от порога закрываются целиком по тейку</span>
    </div>
  );
};

const planText = (g) => {
  const [first, ...rest] = g.plan;
  return `На ${first.at}% пути до тейка закрывается ${first.pct}% позиции` + (rest.length ? `; остальное — ${rest.length} част. по ${rest[0].pct}% на ${rest.map((p) => `${p.at}%`).join(", ")} (последняя — новый тейк).` : " — это и есть новый тейк.");
};

export const GridPanel = () => {
  const [g, setG] = useState(null);
  const [f, setF] = useState(null);
  const cfgKey = g ? JSON.stringify(g.cfg) : "";
  useEffect(() => { if (cfgKey) setF(JSON.parse(cfgKey)); }, [cfgKey]);
  const seq = useRef(0);
  const load = useCallback(() => {
    const n = ++seq.current;
    return api.get("/autotrade/grid").then((r) => { if (n === seq.current) setG(r.data); }).catch(() => {});
  }, []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    if (!g?.job?.running) return undefined;
    const id = setTimeout(load, 6000);
    return () => clearTimeout(id);
  }, [g, load]);
  if (!g || !f) return null;
  const save = async (patch, msg) => {
    try { await api.put("/autotrade/config", patch); toast(msg); await load(); } catch (e) { toast.error(errMsg(e)); }
  };
  const saveCfg = (cfg) => save({ grid_cfg: Object.fromEntries(Object.entries(cfg).map(([k, v]) => [k, typeof v === "string" ? Number(v) : v])) }, "Настройки сетки сохранены — бэктест пересчитывается");
  return (
    <div className="space-y-3 border border-[#1f1f1f] bg-[#0d0d0d] p-3" data-testid="at-grid">
      <div className="flex flex-wrap items-center gap-4">
        <label className="flex items-center gap-2 text-sm text-white">
          <Switch data-testid="at-grid-switch" checked={g.on} onCheckedChange={(v) => save({ grid: v }, v ? "Сетка закрытия включена" : "Сетка закрытия выключена")} />
          <Layers className="w-4 h-4 text-sky-400" />Сетка закрытия
        </label>
        <label className="flex items-center gap-2 text-xs text-neutral-300">
          <Switch data-testid="at-grid-rec-switch" checked={g.rec_only} disabled={!g.on || g.auto} onCheckedChange={(v) => save({ grid_rec: v }, v ? `Сетка только на выбранных связках (${g.keys.length})` : "Сетка на всех связках")} />
          Только выбранные связки ({g.keys.length})
        </label>
        <Link to="/stats" data-testid="at-grid-to-stats" className="text-xs text-sky-400 hover:underline">Рекомендации по связкам — в Статистике →</Link>
      </div>
      <label className="flex items-center gap-2 text-xs text-neutral-300">
        <Switch data-testid="at-grid-range-switch" checked={!!g.cfg.range_only} onCheckedChange={(v) => saveCfg({ ...g.cfg, range_only: v })} />
        Сетка только для боковых стратегий (R-A, R-C)
      </label>
      <AutoGrid on={g.auto} onChange={load} />
      <fieldset disabled={g.auto} className="space-y-3 disabled:opacity-50" data-testid="at-grid-manual">
        <Params g={g} f={f} setF={setF} onSave={saveCfg} />
        <Stops g={g} f={f} onSave={saveCfg} />
        <RrLimit g={g} f={f} setF={setF} onSave={saveCfg} />
      </fieldset>
      <p className="text-[11px] text-neutral-500" data-testid="at-grid-plan">{planText(g)} {g.cfg.be ? "Стоп переносится в безубыток после первой части." : ""} {g.cfg.trail ? `Трейлинг-стоп после первой части: ${g.cfg.trail_r}R за ценой (для связок с применённой рекомендацией — их дистанция).` : ""} {g.cfg.rr_on ? `Только сделки с плановым R:R меньше ${g.cfg.rr_max}R.` : ""}
        {" "}Бэктест и «Как в автоторговле» учитывают сетку только при включённой кнопке.</p>
      <div className="font-mono text-xs text-neutral-300" data-testid="at-grid-stats">
        {g.job.running ? <span className="text-amber-300">Пересчитываю сделки бэктеста по свечам: {g.job.done} из {g.job.total}…</span>
          : <>По бэктесту на всех связках (без трейлинга): {sg(g.all_gain_r)}{g.on ? ` · сейчас учтено ${sg(g.gain_r)} · сработала в ${g.hit} сделках` : ""}</>}
      </div>
      {g.on && g.final_off != null && !g.job.running && (
        <div className="font-mono text-xs text-neutral-300" data-testid="at-grid-effect">
          «Как в автоторговле»: итог <span className={g.final >= g.final_off ? "text-emerald-400" : "text-red-400"}>{usd(g.final)}</span> против {usd(g.final_off)} без сетки
          · R взятых сделок {sg(g.taken_r)} против {sg(g.taken_r_off)}
          {g.final < g.final_off && <span className="text-amber-300"> — сетка здесь уменьшает результат, попробуйте «Только выбранные связки»</span>}
        </div>
      )}
      {g.on && g.executor === "mt5" && !g.ea_ok && <p className="text-xs text-amber-300" data-testid="at-grid-ea">Для этой сетки в MT5 нужен советник v{g.ea_need} — скачайте и скомпилируйте его заново. Старый советник закроет позицию целиком по тейку.</p>}
    </div>
  );
};
