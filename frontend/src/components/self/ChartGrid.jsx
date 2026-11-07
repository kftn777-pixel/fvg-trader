import { useCallback, useEffect, useRef, useState } from "react";
import { CandlestickChart, RefreshCw } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg, fmtDate } from "@/lib/api";
import { Panel, RValue } from "@/components/Primitives";
import { Switch } from "@/components/ui/switch";
import { ChartGridTable } from "@/components/self/ChartGridTable";

const usd = (v) => (v == null ? "—" : `${Number(v).toLocaleString("ru-RU", { maximumFractionDigits: 0 })} $`);

const Tile = ({ label, children, sub, testId }) => (
  <div data-testid={testId} className="border border-[#1f1f1f] bg-[#0a0a0a] p-3">
    <div className="text-[10px] uppercase tracking-[0.14em] text-neutral-500 mb-1">{label}</div>
    <div className="font-mono text-lg font-bold text-white">{children}</div>
    {sub && <div className="text-[11px] text-neutral-500 font-mono mt-0.5">{sub}</div>}
  </div>
);

const Controls = ({ d, save, rerun, busy }) => (
  <div className="flex flex-wrap items-center gap-5">
    <div className="flex items-center gap-2 text-xs text-neutral-300">Частей закрытия
      <div className="flex border border-[#262626]" data-testid="cgrid-levels">
        {[4, 5].map((n) => (
          <button key={n} data-testid={`cgrid-levels-${n}`} disabled={busy} onClick={() => save({ levels: n })}
            className={`px-3 h-8 text-xs font-mono transition-colors duration-150 ${d.cfg.levels === n ? "bg-amber-500 text-black font-bold" : "text-neutral-400 hover:text-white"}`}>{n}</button>
        ))}
      </div>
    </div>
    <label className="flex items-center gap-2 text-xs text-neutral-300">
      <Switch data-testid="cgrid-be-switch" checked={d.cfg.be} disabled={busy} onCheckedChange={(v) => save({ be: v })} />Безубыток после первой части
    </label>
    <label className="flex items-center gap-2 text-xs text-neutral-300">
      <Switch data-testid="cgrid-only-gain-switch" checked={d.cfg.only_gain} disabled={busy} onCheckedChange={(v) => save({ only_gain: v })} />Только связки с плюсом на обеих половинах истории
    </label>
    <button data-testid="cgrid-rerun" disabled={busy || d.job.running} onClick={rerun}
      className="flex items-center gap-1.5 h-8 px-3 text-xs border border-[#262626] text-neutral-300 hover:border-amber-500/60 hover:text-amber-200 disabled:opacity-40 transition-colors duration-150">
      <RefreshCw className={`w-3.5 h-3.5 ${d.job.running ? "animate-spin" : ""}`} />Пересчитать</button>
  </div>
);

const Summary = ({ t, sim, on }) => (
  <div className="grid grid-cols-2 lg:grid-cols-4 gap-3" data-testid="cgrid-summary">
    <Tile label="Сделок с уровнями" testId="cgrid-tile-n" sub={`из ${t.n} · закрытий частями ${t.hit}`}>{t.n_lv}</Tile>
    <Tile label="Все связки: без сетки → по графику" testId="cgrid-tile-all" sub={<>прирост <RValue r={t.gain_r} /> · на 2-й половине <RValue r={t.gain2_r} /></>}>
      <RValue r={t.base_r} /> → <RValue r={t.cg_r} /></Tile>
    <Tile label="Связки с плюсом на обеих половинах" testId="cgrid-tile-rec" sub={<>прирост <RValue r={t.rec_gain_r} /> · на 2-й половине <RValue r={t.rec_gain2_r} /></>}>
      {t.rec} <span className="text-neutral-500 text-sm">из {t.combos}</span></Tile>
    <Tile label="Как в автоторговле" testId="cgrid-tile-sim" sub={on && sim.final != null ? <>взятые сделки <RValue r={sim.taken_r_off} /> → <RValue r={sim.taken_r} /></> : "включите режим — посчитаю с вашими правилами"}>
      {on && sim.final != null ? <>{usd(sim.final_off)} → <span className={sim.final >= sim.final_off ? "text-emerald-400" : "text-red-400"}>{usd(sim.final)}</span></> : "—"}</Tile>
  </div>
);

const Progress = ({ job }) => (
  <div data-testid="cgrid-progress" className="border border-[#262626] p-3">
    <div className="font-mono text-xs text-neutral-400 mb-2">{job.stage} · {job.done}/{job.total}</div>
    <div className="h-1.5 bg-[#1a1a1a]"><div className="h-1.5 bg-amber-500 transition-[width] duration-500" style={{ width: `${(job.done / Math.max(job.total, 1)) * 100}%` }} /></div>
  </div>
);

export const ChartGrid = () => {
  const [d, setD] = useState(null);
  const [busy, setBusy] = useState(false);
  const timer = useRef(null);
  const load = useCallback(() => api.get("/cgrid").then((r) => setD(r.data)).catch((e) => toast.error(errMsg(e))), []);
  useEffect(() => { load(); return () => clearInterval(timer.current); }, [load]);
  const running = d?.job?.running;
  useEffect(() => { clearInterval(timer.current); if (running) timer.current = setInterval(load, 3000); }, [running, load]);
  const save = async (patch, msg) => {
    setBusy(true);
    try { await api.put("/cgrid/config", patch); if (msg) toast.success(msg); await load(); } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  const rerun = async () => { try { await api.post("/cgrid/run"); toast("Пересчёт запущен (1–3 мин)"); setTimeout(load, 800); } catch (e) { toast.error(errMsg(e)); } };
  const right = d && (
    <label className="flex items-center gap-2 text-xs text-neutral-300" data-testid="cgrid-toggle">
      <span className={d.on ? "text-amber-300 font-semibold" : ""}>{d.on ? "Включено" : "Выключено"}</span>
      <Switch data-testid="cgrid-switch" checked={d.on} disabled={busy}
        onCheckedChange={(v) => save({ on: v }, v ? "«Торговать по графику» включено для новых сделок и бэктеста" : "«Торговать по графику» выключено")} />
    </label>
  );
  return (
    <Panel title="Торговать по графику" testId="cgrid-panel" right={right}>
      {!d ? <div className="font-mono text-xs text-neutral-500 animate-pulse">загрузка…</div> : (
        <div className="space-y-5">
          <div className="flex gap-3 items-start">
            <CandlestickChart className="w-5 h-5 text-amber-400 shrink-0 mt-0.5" />
            <p className="text-sm text-neutral-400 max-w-4xl">Сделка закрывается {d.cfg.levels} равными частями в зоне, где сделки этой пары и стратегии по истории чаще всего разворачивались, — не дожидаясь тейка.
              Зона — самый узкий диапазон хода в плюс (MFE), где лежит половина сделок, прошедших ≥{d.rules.floor}R; уровни сдвигаются на небольшую поправку по текущей волатильности (ATR к стопу) и фазе рынка (×0.8…1.2) и всегда ниже {Math.round(d.rules.cap * 100)}% пути до тейка.
              Если сделок пары меньше {d.rules.min_n} — берётся история типа актива с этой стратегией; если лот мал для деления — частей меньше.</p>
          </div>
          <Controls d={d} save={save} rerun={rerun} busy={busy} />
          {d.grid_on && <p className="text-[11px] text-amber-200/80 border-l-2 border-amber-500/40 pl-3" data-testid="cgrid-grid-note">Включена «Сетка закрытия» в Автоторговле: на связках, где работает «По графику», применяется только «По графику».</p>}
          {running && <Progress job={d.job} />}
          {d.job.error && <p className="text-xs text-red-400" data-testid="cgrid-error">Ошибка пересчёта: {d.job.error}</p>}
          {d.totals ? (
            <>
              <Summary t={d.totals} sim={d.sim} on={d.on} />
              <ChartGridTable rows={d.rows} />
              <p className="text-[11px] text-neutral-600" data-testid="cgrid-footnote">Расчёт {fmtDate(d.at)}{d.fresh ? "" : " · устарел, идёт пересчёт"}. Каждой сделке бэктеста уровни строятся только по сделкам, закрытым до её сигнала (без заглядывания вперёд), затем она проигрывается по H4: внутри свечи стоп считается раньше уровней.
                «Без сетки» — сделки как есть; «Как в автоторговле» — ваш депозит, риск и лимиты, по сравнению с теми же правилами без «По графику». Половины — по дате сигнала{d.mid ? ` (граница ${fmtDate(d.mid)})` : ""}.</p>
            </>
          ) : !running && <p className="text-sm text-neutral-500">Расчёт ещё не готов — нажмите «Пересчитать».</p>}
        </div>
      )}
    </Panel>
  );
};
