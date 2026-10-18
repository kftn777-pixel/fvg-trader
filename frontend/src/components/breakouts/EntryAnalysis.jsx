import { useCallback, useEffect, useState } from "react";
import { FlaskConical } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg, fmtDate } from "@/lib/api";
import { Panel } from "@/components/Primitives";
import { Switch } from "@/components/ui/switch";
import { PackagesPanel } from "@/components/self/PackagesPanel";
import { StopTable } from "@/components/stats/StopOptPanel";

const R = ({ m, testId }) => (
  <span data-testid={testId} className={`font-mono text-xs ${m.total_r > 0 ? "text-emerald-400" : m.total_r < 0 ? "text-red-400" : "text-neutral-400"}`}>
    {m.total_r > 0 ? "+" : ""}{m.total_r}R<span className="text-neutral-600"> · {m.n}</span>
  </span>
);

const VariantTable = ({ rows }) => (
  <table className="w-full text-sm" data-testid="entry-variants">
    <thead><tr className="text-[10px] uppercase tracking-wider text-neutral-500 text-left">
      <th className="pb-2 font-medium">Параметр</th><th className="pb-2 font-medium">Значение</th><th className="pb-2 font-medium">Вся история · N</th>
      <th className="pb-2 font-medium">Обучение 70%</th><th className="pb-2 font-medium">Проверка 30%</th><th className="pb-2 font-medium">PF</th><th className="pb-2 font-medium">WR</th><th className="pb-2 font-medium">Не исполн.</th>
    </tr></thead>
    <tbody>{rows.map((r, i) => (
      <tr key={`${r.param}-${r.value}`} data-testid={`entry-variant-${i}`} className={`border-t border-[#1a1a1a] ${r.current ? "bg-[#3b82f6]/10" : ""}`}>
        <td className="py-1.5 text-xs text-neutral-400">{r.label}</td>
        <td className="py-1.5 text-xs">{r.value_label}{r.current && <span className="ml-2 text-[10px] text-[#3b82f6]">сейчас</span>}</td>
        <td><R m={r.all} /></td><td><R m={r.train} /></td><td><R m={r.test} /></td>
        <td className="font-mono text-xs">{r.all.pf}</td><td className="font-mono text-xs">{r.all.winrate}%</td>
        <td className="font-mono text-xs text-neutral-500">{r.no_fill || 0}</td>
      </tr>
    ))}</tbody>
  </table>
);

export const EntryAnalysis = ({ onChanged, tick }) => {
  const [d, setD] = useState(null);
  const [pkgs, setPkgs] = useState([]);
  const load = useCallback(() => Promise.all([api.get("/breakouts/entry"), api.get("/breakouts/packages", { params: { kind: "entry" } })])
    .then(([a, b]) => { setD(a.data); setPkgs(b.data); }), []);
  useEffect(() => { load(); }, [load, tick]);
  const busy = d?.status.running || d?.status.reapplying;
  useEffect(() => {
    if (!busy) return undefined;
    const id = setInterval(load, 3000);
    return () => clearInterval(id);
  }, [busy, load]);
  const run = async () => {
    try { await api.post("/breakouts/entry/run"); toast("Самоанализ входа запущен (~1–2 мин)"); setTimeout(load, 800); } catch (e) { toast.error(errMsg(e)); }
  };
  const auto = async (v) => {
    try { await api.put("/breakouts/config", { entry_auto: v }); await load(); } catch (e) { toast.error(errMsg(e)); }
  };
  const done = () => { load(); onChanged(); setTimeout(() => { load(); onChanged(); }, 4000); };
  if (!d) return null;
  const l = d.last;
  const cur = d.current;
  return (
    <Panel title="Самоанализ входа в пробоях · что-если на истории" testId="entry-analysis"
      right={<div className="flex items-center gap-4">
        <label className="flex items-center gap-2 text-xs text-neutral-300" title="Применять улучшение автоматически, если оно подтвердилось на последних 30% истории">
          <Switch data-testid="entry-auto-switch" checked={d.entry_auto} onCheckedChange={auto} />Авто-применение
        </label>
        <button data-testid="entry-run-button" disabled={busy} onClick={run} className="flex items-center gap-2 h-8 px-3 text-xs rounded-sm bg-[#3b82f6] hover:bg-blue-500 text-white disabled:opacity-50">
          <FlaskConical className="w-3.5 h-3.5" />{d.status.running ? (d.status.stage === "replay" ? `Расчёт вариантов ${d.status.evals || 0}…` : `Свечи ${d.status.done}/${d.status.total}`) : d.status.reapplying ? "Пересчёт истории…" : "Запустить анализ"}
        </button>
      </div>}>
      <div className="flex flex-wrap gap-2 mb-4" data-testid="entry-current">
        {Object.entries(d.params).map(([k, p]) => (
          <span key={k} className="text-xs border border-[#262626] px-2 py-1"><span className="text-neutral-500">{p.label}: </span>
            <span data-testid={`entry-current-${k}`} className="text-white">{p.values.find((v) => v.value === cur[k])?.label ?? cur[k]}</span></span>
        ))}
      </div>
      {!l ? <div className="text-sm text-neutral-500">Анализ ещё не запускался. Каждое воскресенье он запускается автоматически.</div> : l.error ? <div className="text-sm text-amber-300">{l.error}</div> : (
        <div className="space-y-4">
          <div data-testid="entry-last-run" className="text-xs text-neutral-500 font-mono">
            {fmtDate(l.at)} · {l.trigger === "cron" ? "по расписанию" : "вручную"} · вариантов проверено {l.evals} · проверка на сделках с {fmtDate(l.split_time)}
          </div>
          <div data-testid="entry-best" className="text-sm border-l-2 pl-3 border-[#3b82f6]">
            {l.steps.length ? <>Лучшая комбинация на обучении: <span className="text-white">{l.steps.join("; ")}</span> ·{" "}
              обучение <R m={l.best_score.train} /> (сейчас <R m={l.base.train} />) · проверка <R m={l.best_score.test} /> (сейчас <R m={l.base.test} />)
              {l.package && <div className="text-xs mt-1 text-neutral-400">Пакет: {l.package.status === "proposed" ? "предложен — примените ниже" : l.package.status === "applied" ? "применён автоматически" : l.package.reason}</div>}</>
              : "Текущие параметры входа лучшие — улучшений не найдено."}
          </div>
          <div className="overflow-x-auto scroll-thin"><VariantTable rows={l.table} /></div>
          {l.stop_table && <div className="overflow-x-auto scroll-thin">
            <div className="text-[11px] uppercase tracking-[0.15em] text-neutral-500 mb-2">Расширение стопа · тейк на той же цене / R:R сохраняется</div>
            <StopTable testId="entry-stop-table" current={{ buf: cur.sl_buffer_atr, mult: cur.sl_mult, tp: cur.tp_mode }}
              rows={l.stop_table.map((r) => ({ ...r, tp: r.tp_mode, label: !r.buf && r.mult === 1 ? "без расширения" : `стоп ${r.buf ? `+${r.buf} ATR` : `×${r.mult}`} · ${r.tp_label}` }))} />
          </div>}
          <p className="text-[11px] text-neutral-600">Каждый параметр меняется по одному от текущих настроек; учитываются текущие фильтры и отключённые инструменты. Лимитные варианты ждут ретеста FVG не дольше «макс. ожидания» после пробоя, иначе сделки нет.</p>
        </div>
      )}
      <div className="mt-5">
        <PackagesPanel items={pkgs} onDone={done} base="/breakouts/packages" title="Пакеты входа · история и откат" />
      </div>
    </Panel>
  );
};
