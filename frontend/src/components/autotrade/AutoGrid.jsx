import { useCallback, useEffect, useRef, useState } from "react";
import { Sparkles, Wand2 } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg, fmtDate } from "@/lib/api";
import { Switch } from "@/components/ui/switch";

const sg = (x) => (x == null ? "—" : `${x > 0 ? "+" : ""}${x}R`);

const Losers = ({ l }) => (
  <div className="text-[11px] text-neutral-500" data-testid="grid-auto-losers">
    Сделки в стоп, дошедшие до 30–80% пути к тейку: <b className="text-neutral-300">{l.band}</b> из {l.losers} убыточных ({l.share}%)
    {l.q.length > 0 && <> · четверть разворачивается до {l.q[0]}%, половина до {l.q[1]}%, три четверти до {l.q[2]}%</>}
    <div className="flex items-end gap-1 mt-1 h-10">
      {l.hist.map((h) => {
        const mx = Math.max(...l.hist.map((x) => x.n), 1);
        return <div key={h.from} title={`${h.from}–${h.from + 5}%: ${h.n}`} className="w-5 bg-sky-500/50" style={{ height: `${(h.n / mx) * 100}%` }} />;
      })}
      <span className="ml-1 text-[10px]">30% → 80%</span>
    </div>
  </div>
);

const Result = ({ r }) => {
  const c = r.cfg;
  return (
    <div className="font-mono text-xs text-neutral-300 space-y-1" data-testid="grid-auto-result">
      <div>Подобрано {fmtDate(r.at)} по {r.oos ? `${r.trades1 ?? "…"} сделкам первой половины (до ${fmtDate(r.mid)}) из ${r.trades}` : `${r.trades} сделкам`}: сумма R без сетки {sg(r.base_r)} · ваши прежние настройки {sg(r.cur_r)} · «Авто» <b className="text-emerald-400">{sg(r.auto_r)}</b></div>
      {r.oos && <div>Вторая половина: без сетки {sg(r.base2_r)} · прежние {sg(r.cur2_r)} · «Авто» <b className={r.auto2_r >= r.base2_r ? "text-emerald-400" : "text-red-400"}>{sg(r.auto2_r)}</b></div>}
      <div className="text-neutral-500">{c.first_pct}% на {c.first_at}% пути · остальное {c.steps} шаг. до {c.far}% · {c.be ? "безубыток" : "без безубытка"} · {c.trail ? "трейлинг по связкам" : "без трейлинга"} · {c.rr_on ? `R:R < ${c.rr_max}` : "любой R:R"} · связок с сеткой: {r.keys.length}{r.applied ? " — применено" : ""}</div>
    </div>
  );
};

const Ideas = ({ ideas, onAccept }) => (!ideas?.length ? null : (
  <div className="space-y-2" data-testid="grid-auto-ideas">
    <div className="text-[11px] uppercase tracking-[0.12em] text-amber-300 flex items-center gap-1"><Sparkles className="w-3 h-3" />«Авто» предлагает — нужно ваше разрешение</div>
    {ideas.map((i) => (
      <div key={i.id} className="flex flex-wrap items-center gap-3 border border-amber-500/20 bg-amber-500/5 px-3 py-2" data-testid={`grid-auto-idea-${i.id}`}>
        <div className="flex-1 min-w-[240px]"><div className="text-xs text-white">{i.title}{i.gain_r != null ? ` (${sg(i.gain_r)}${i.gain_label ? ` ${i.gain_label}` : ""})` : ""}</div><div className="text-[11px] text-neutral-500">{i.text}</div></div>
        <button data-testid={`grid-auto-accept-${i.id}`} onClick={() => onAccept(i)} className="h-7 px-3 text-xs border border-amber-500/50 text-amber-300 hover:bg-amber-500/10 transition-colors duration-150">Внедрить</button>
      </div>
    ))}
  </div>
));

export const AutoGrid = ({ on, onChange }) => {
  const [s, setS] = useState(null);
  const seq = useRef(0);
  const load = useCallback(() => {
    const n = ++seq.current;
    return api.get("/autotrade/grid/auto").then((r) => { if (n === seq.current) setS(r.data); }).catch(() => {});
  }, []);
  useEffect(() => { load(); }, [load, on]);
  useEffect(() => {
    if (!s?.running) return undefined;
    const id = setTimeout(async () => { await load(); }, 4000);
    return () => clearTimeout(id);
  }, [s, load]);
  const [was, setWas] = useState(false);
  useEffect(() => { if (was && s && !s.running) onChange(); setWas(!!s?.running); }, [s?.running]); // eslint-disable-line react-hooks/exhaustive-deps
  const act = async (fn, msg) => { try { await fn(); toast(msg); await load(); onChange(); } catch (e) { toast.error(errMsg(e)); } };
  if (!s) return null;
  const last = s.last;
  return (
    <div className="space-y-2 border border-emerald-500/20 bg-emerald-500/[0.03] p-3" data-testid="grid-auto">
      <div className="flex flex-wrap items-center gap-4">
        <label className="flex items-center gap-2 text-sm text-white">
          <Switch data-testid="grid-auto-switch" checked={on} onCheckedChange={(v) => act(() => api.put("/autotrade/config", { grid_auto: v }), v ? "Режим «Авто» включён — подбираю настройки" : "Режим «Авто» выключен — настройки можно менять вручную")} />
          <Wand2 className="w-4 h-4 text-emerald-400" />Авто
        </label>
        <button data-testid="grid-auto-run" disabled={s.running} onClick={() => act(() => api.post("/autotrade/grid/auto/run"), "Подбираю сетку — займёт до минуты")}
          className="h-8 px-3 text-xs border border-emerald-500/50 text-emerald-300 hover:bg-emerald-500/10 disabled:opacity-40 transition-colors duration-150">{s.running ? "Подбираю…" : "Подобрать сейчас"}</button>
        {s.running && <span className="text-xs text-amber-300" data-testid="grid-auto-stage">{s.stage}</span>}
      </div>
      <p className="text-[11px] text-neutral-500">Подбирает уровни и шаг сетки, безубыток и трейлинг, порог R:R и связки пара × стратегия на максимум суммы R по сделкам бэктеста. В режиме «Авто» ручные поля заблокированы, а настройки перебираются после каждого нового бэктеста.</p>
      {last?.error && <p className="text-xs text-red-400" data-testid="grid-auto-error">Подбор не удался: {last.error}</p>}
      {last?.losers && <Losers l={last.losers} />}
      {last?.cfg && <Result r={last} />}
      <Ideas ideas={last?.ideas} onAccept={(i) => act(() => api.post(`/autotrade/grid/auto/accept/${i.id}`), `Внедрено: ${i.title}`)} />
    </div>
  );
};
