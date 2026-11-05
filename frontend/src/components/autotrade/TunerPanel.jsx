import { useCallback, useEffect, useRef, useState } from "react";
import { FlaskConical, Square } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg, fmtDate } from "@/lib/api";
import { Panel } from "@/components/Primitives";
import { Checkbox } from "@/components/ui/checkbox";

const sg = (x) => `${x > 0 ? "+" : ""}${x}R`;
const usd = (v) => {
  const n = Number(v);
  if (Math.abs(n) >= 1e9) return `${(n / 1e9).toLocaleString("ru-RU", { maximumFractionDigits: 1 })} млрд $`;
  if (Math.abs(n) >= 1e6) return `${(n / 1e6).toLocaleString("ru-RU", { maximumFractionDigits: 1 })} млн $`;
  return `${n.toLocaleString("ru-RU", { maximumFractionDigits: 0 })} $`;
};
const yes = (v) => (v ? "да" : "нет");
const gridTxt = (g) => (g ? `${g.first_pct}% на ${g.first_at}%, ${g.steps} шаг. до ${g.far}%${g.be ? ", безубыток" : ""}${g.trail ? `, трейлинг ${g.trail_r}R` : ""}${g.rr_on ? `, R:R < ${g.rr_max}` : ""}${g.range_only ? ", только боковые" : ""}` : "—");
const LBL = {
  risk_pct: ["Риск на сделку", (v) => `${v}%`], max_open: ["Лимит открытых сделок", String], daily_loss_pct: ["Дневной стоп", (v) => (v >= 100 ? "нет" : `${v}%`)],
  one_per_pair: ["Одна сделка на пару", yes], pair_mode: ["Второй сигнал по паре", (v) => (v === "reverse" ? "разворот" : "блок")],
  sources: ["Источники сигналов", (v) => [v?.main && "движок", v?.bo && "пробои W"].filter(Boolean).join(" + ") || "—"], grid: ["Сетка закрытия", yes],
  grid_rec: ["Сетка только на выбранных связках", yes], grid_cfg: ["Сетка", gridTxt], grid_keys: ["Связок с сеткой", String], wtp: ["Цель — W фрактал", yes],
  wtp_strats: ["Стратегии с W целью", (v) => (v || []).join(", ")], off: ["Отключённых связок пара × стратегия", String],
};
const label = (k) => (k.startsWith("engine.") ? [`Движок: ${k.slice(7)}`, String] : LBL[k] || [k, String]);

const Nums = ({ m, testId }) => (
  <div className="grid grid-cols-2 gap-x-4 gap-y-1 font-mono text-xs" data-testid={testId}>
    <span className="text-neutral-500">R 1-я / 2-я половина</span><span>{sg(m.h1.r)} / <b className="text-white">{sg(m.h2.r)}</b></span>
    <span className="text-neutral-500">Итог $ 1-я / 2-я</span><span>{usd(m.h1.final)} / <b className="text-white">{usd(m.h2.final)}</b></span>
    <span className="text-neutral-500">Просадка 1-я / 2-я</span><span>{m.h1.dd}% / {m.h2.dd}%</span>
  </div>
);

const Variant = ({ v, base, onApply, busy }) => (
  <div className="border border-[#262626] bg-[#0d0d0d] p-3 space-y-2 flex flex-col" data-testid={`tuner-variant-${v.id}`}>
    <div className="text-sm text-white font-semibold">{v.title}</div>
    <Nums m={v.m} testId={`tuner-variant-${v.id}-nums`} />
    <div className="text-[11px] text-neutral-500">Было: {sg(base.h2.r)} и {usd(base.h2.final)} на 2-й половине</div>
    <ul className="text-[11px] text-neutral-300 space-y-0.5 flex-1" data-testid={`tuner-variant-${v.id}-changes`}>
      {!v.changes.length && <li className="text-neutral-500">Лучше текущих настроек не нашлось</li>}
      {v.changes.map((ch) => { const [l, f] = label(ch.k); return <li key={ch.k}>{l}: <span className="text-neutral-500">{f(ch.from)}</span> → <b className="text-emerald-300">{f(ch.to)}</b></li>; })}
    </ul>
    <button data-testid={`tuner-apply-${v.id}`} disabled={busy || !v.changes.length} onClick={() => onApply(v)}
      className="h-8 px-3 text-xs border border-emerald-500/50 text-emerald-300 hover:bg-emerald-500/10 disabled:opacity-40 transition-colors duration-150">Применить</button>
  </div>
);

export const TunerPanel = () => {
  const [s, setS] = useState(null);
  const [engine, setEngine] = useState(false);
  const seq = useRef(0);
  const load = useCallback(() => {
    const n = ++seq.current;
    return api.get("/tuner").then((r) => { if (n === seq.current) setS(r.data); }).catch(() => {});
  }, []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    if (!s?.running) return undefined;
    const id = setTimeout(load, 4000);
    return () => clearTimeout(id);
  }, [s, load]);
  const act = async (fn, msg) => { try { const r = await fn(); toast(typeof msg === "function" ? msg(r.data) : msg); await load(); } catch (e) { toast.error(errMsg(e)); } };
  if (!s) return null;
  const log = (s.log || []).slice(-25).reverse();
  return (
    <Panel title="Автонастройщик" testId="tuner-panel">
      <div className="space-y-3">
        <div className="flex flex-wrap items-center gap-4">
          <button data-testid="tuner-run" disabled={s.running} onClick={() => act(() => api.post("/tuner/run", { engine }), "Автонастройщик запущен")}
            className="h-9 px-4 text-sm border border-emerald-500/60 text-emerald-300 hover:bg-emerald-500/10 disabled:opacity-40 transition-colors duration-150 flex items-center gap-2">
            <FlaskConical className="w-4 h-4" />{s.running ? "Подбираю…" : "Подобрать лучшие настройки"}</button>
          <label className="flex items-center gap-2 text-xs text-neutral-300">
            <Checkbox data-testid="tuner-engine" checked={engine} disabled={s.running} onCheckedChange={(v) => setEngine(!!v)} />
            Включая параметры стратегий движка (каждая проверка — полный бэктест, около часа)
          </label>
          {s.running && <button data-testid="tuner-stop" onClick={() => act(() => api.post("/tuner/stop"), "Останавливаю — покажу лучшее найденное")}
            className="h-8 px-3 text-xs border border-red-500/40 text-red-300 hover:bg-red-500/10 flex items-center gap-1"><Square className="w-3 h-3" />Стоп</button>}
        </div>
        <p className="text-[11px] text-neutral-500">Перебирает гипотезы: риск, лимиты, одна сделка на пару или разворот, источники, сетку, цель на W фрактал и какие связки торговать. Гипотеза принимается, только если улучшает результат на первой половине бэктеста{s.mid ? ` (до ${fmtDate(s.mid)})` : ""} и не ухудшает на второй. Ничего не меняется, пока вы не нажмёте «Применить» (при этом режим «Авто» сетки выключается, чтобы не перезаписать найденное).</p>
        {s.running && <div className="text-xs text-amber-300 font-mono" data-testid="tuner-stage">{s.stage} · проверено гипотез: {s.tested || 0}</div>}
        {s.interrupted && <div className="text-xs text-amber-300" data-testid="tuner-interrupted">Прошлый подбор прервался (перезапуск сервера) — запустите заново.</div>}
        {s.stopped && !s.running && <div className="text-xs text-amber-300" data-testid="tuner-stopped">Подбор остановлен — результат частичный{(s.done_variants || []).length < 5 ? ": не все варианты успели посчитаться" : ""}.</div>}
        {s.error && <div className="text-xs text-red-400" data-testid="tuner-error">Ошибка подбора: {s.error}</div>}
        {s.base && (
          <div className="space-y-2">
            <div className="text-xs text-neutral-400 max-w-xl">Сейчас: <Nums m={s.base} testId="tuner-base" /></div>
            <div className="grid md:grid-cols-3 xl:grid-cols-5 gap-3">
              {(s.variants || []).map((v) => <Variant key={v.id} v={v} base={s.base} busy={s.running}
                onApply={(x) => act(() => api.post(`/tuner/apply/${x.id}`), (r) => (r.engine_changed ? `«${x.title}» применён — параметры движка изменены, бэктест перезапущен` : `«${x.title}» применён`))} />)}
            </div>
            {s.finished && !s.running && <div className="text-[11px] text-neutral-500">{s.stopped ? "Остановлено" : "Готово"} {fmtDate(s.finished)} · проверено гипотез: {s.tested} · {Math.round((s.secs || 0) / 60)} мин</div>}
          </div>
        )}
        {log.length > 0 && (
          <details className="text-[11px]" data-testid="tuner-log">
            <summary className="cursor-pointer text-neutral-400">Журнал гипотез (последние {log.length})</summary>
            <div className="mt-1 space-y-0.5 font-mono max-h-64 overflow-y-auto scroll-thin">
              {log.map((l, i) => <div key={i} className={l.ok ? "text-emerald-300" : "text-neutral-500"}>{l.ok ? "✓" : "·"} [{l.v}] {l.h}: {sg(l.r1)} / {sg(l.r2)}</div>)}
            </div>
          </details>
        )}
      </div>
    </Panel>
  );
};
