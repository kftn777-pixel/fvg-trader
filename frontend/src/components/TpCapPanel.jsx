import { useCallback, useEffect, useState } from "react";
import { Target } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg, fmtDate, STRATEGY_NAMES } from "@/lib/api";
import { Panel } from "@/components/Primitives";
import { Switch } from "@/components/ui/switch";

const RANGE = ["R-A", "R-C"];
const sg = (v) => `${v > 0 ? "+" : ""}${v}R`;
const tone = (v) => (v > 0 ? "text-emerald-400" : v < 0 ? "text-red-400" : "text-neutral-400");
const R = ({ m }) => <span className={`font-mono text-xs ${tone(m.total_r)}`}>{sg(m.total_r)}<span className="text-neutral-600"> · {m.n}</span></span>;

const Control = ({ st, cap, caps, onSet, busy }) => {
  const [size, setSize] = useState(cap || 2);
  useEffect(() => { if (cap) setSize(cap); }, [cap]);
  return (
    <div className="flex flex-wrap items-center gap-3 text-sm" data-testid={`tpcap-control-${st}`}>
      <Switch data-testid={`tpcap-switch-${st}`} checked={!!cap} disabled={busy} onCheckedChange={(v) => onSet(st, v ? size : null)} />
      <span className="w-48">{STRATEGY_NAMES[st]}</span>
      <span className="text-xs text-neutral-500">тейк не больше</span>
      <select data-testid={`tpcap-size-${st}`} value={size} disabled={!cap || busy} onChange={(e) => { setSize(Number(e.target.value)); onSet(st, Number(e.target.value)); }}
        className="h-8 bg-[#0a0a0a] border border-[#262626] px-2 font-mono text-xs disabled:opacity-40">
        {caps.map((c) => <option key={c} value={c}>{c}R</option>)}
      </select>
      <span data-testid={`tpcap-current-${st}`} className={`text-xs ${cap ? "text-amber-300" : "text-neutral-500"}`}>{cap ? `сейчас: не больше ${cap}R` : "сейчас: без ограничения — тейк на границе боковика"}</span>
    </div>
  );
};

const Table = ({ s, st }) => (
  <div className="overflow-x-auto scroll-thin">
    <div className="text-xs text-neutral-300 mb-1">{STRATEGY_NAMES[st]} · <span data-testid={`tpcap-why-${st}`} className="text-neutral-400">{s.why}</span></div>
    <table className="w-full text-sm" data-testid={`tpcap-table-${st}`}>
      <thead><tr className="text-[10px] uppercase tracking-wider text-neutral-500 text-left">
        {["Тейк", "Вся история · N", "Обучение 70%", "Проверка 30%", "WR", "PF", "Просадка", "Серия убытков"].map((h) => <th key={h} className="pb-2 font-medium">{h}</th>)}
      </tr></thead>
      <tbody>{s.rows.map((r) => (
        <tr key={r.label} data-testid={`tpcap-row-${st}-${r.cap ?? "off"}`} className={`border-t border-[#1a1a1a] ${r.cap === s.chosen ? "bg-[#3b82f6]/10" : ""}`}>
          <td className="py-1.5 text-xs">{r.label}{r.cap === s.chosen && <span className="ml-2 text-[10px] text-[#3b82f6]">выбрано</span>}</td>
          <td><R m={r.all} /></td><td><R m={r.train} /></td><td><R m={r.test} /></td>
          <td className="font-mono text-xs">{r.all.winrate}%</td><td className="font-mono text-xs">{r.all.pf}</td>
          <td className="font-mono text-xs text-red-300">−{r.max_dd}R</td><td className="font-mono text-xs">{r.streak}</td>
        </tr>
      ))}</tbody>
    </table>
  </div>
);

export const TpCapPanel = () => {
  const [d, setD] = useState(null);
  const load = useCallback(() => api.get("/tpcap").then((r) => setD(r.data)).catch((e) => toast.error(errMsg(e))), []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    if (!d?.status.running) return undefined;
    const id = setInterval(load, 4000);
    return () => clearInterval(id);
  }, [d?.status.running, load]);
  const set = async (st, cap) => {
    try {
      const r = await api.put("/tpcap", { strategy: st, cap });
      setD((x) => ({ ...x, current: r.data.current }));
      toast.success(cap ? `${st}: тейк не больше ${cap}R` : `${st}: ограничение тейка выключено`);
    } catch (e) { toast.error(errMsg(e)); }
  };
  const run = async () => {
    try { await api.post("/tpcap/run"); toast("Подбор тейка для боковика запущен (~3–4 мин)"); setTimeout(load, 800); } catch (e) { toast.error(errMsg(e)); }
  };
  if (!d) return null;
  const l = d.last;
  return (
    <Panel title="Боковик · ограничение тейка (R-A и R-C)" testId="tpcap-panel"
      right={<button data-testid="tpcap-run" disabled={d.status.running} onClick={run} className="flex items-center gap-2 h-8 px-3 text-xs rounded-sm bg-[#3b82f6] hover:bg-blue-500 text-white disabled:opacity-50">
        <Target className="w-3.5 h-3.5" />{d.status.running ? `Прогон ${d.status.done}/${d.status.total}` : "Подобрать"}</button>}>
      <div className="space-y-3">
        {RANGE.map((st) => <Control key={st} st={st} cap={d.current[st]} caps={d.caps} onSet={set} busy={d.status.running} />)}
        {l ? <div className="space-y-4 pt-2">
          <div className="text-xs text-neutral-500 font-mono" data-testid="tpcap-last">подбор {fmtDate(l.at)} · пар {l.pairs} · проверка на сделках с {fmtDate(l.split_time)}</div>
          {RANGE.map((st) => l.strategies[st] && <Table key={st} s={l.strategies[st]} st={st} />)}
        </div> : <div className="text-xs text-neutral-500" data-testid="tpcap-empty">Подбор ещё не запускался.</div>}
        <p className="text-[11px] text-neutral-600">Без ограничения тейк стоит на противоположной границе боковика. Если включить, тейк ставится не дальше N R от входа. «Подобрать» прогоняет историю
          без ограничения и с 1.5…5R и для каждой стратегии сам включает ограничение и выбирает размер, только если он лучше «без ограничения» и на первых 70%, и на последних 30% истории; иначе выключает.
          Действует на новые сигналы; пробои W не затрагиваются.</p>
      </div>
    </Panel>
  );
};
