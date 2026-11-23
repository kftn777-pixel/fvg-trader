import { useEffect, useState } from "react";
import { Code2, Loader2, Wand2 } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg } from "@/lib/api";
import { Panel } from "@/components/Primitives";
import { RunControls } from "@/components/tester/RunControls";
import { RunResult } from "@/components/tester/RunResult";

const SpecEditor = ({ s, onChange }) => {
  const [open, setOpen] = useState(false);
  const [txt, setTxt] = useState("");
  useEffect(() => { setTxt(JSON.stringify(s.spec, null, 2)); }, [s.spec]);
  const save = async () => {
    try { await api.put(`/tester/strategies/${s.id}/spec`, { spec: JSON.parse(txt) }); toast("Правила сохранены"); onChange(); }
    catch (e) { toast.error(e instanceof SyntaxError ? "JSON с ошибкой" : errMsg(e)); }
  };
  return (
    <div>
      <button data-testid="tester-spec-toggle" onClick={() => setOpen((x) => !x)} className="text-xs text-neutral-400 hover:text-white flex items-center gap-1.5 transition-colors duration-150">
        <Code2 className="w-3.5 h-3.5" />{open ? "Скрыть" : "Показать"} спецификацию (JSON)</button>
      {open && <>
        <textarea data-testid="tester-spec-json" value={txt} onChange={(e) => setTxt(e.target.value)} rows={14}
          className="mt-2 w-full bg-[#0a0a0a] border border-[#262626] p-3 font-mono text-[11px] outline-none focus:border-[#3b82f6]" />
        <button data-testid="tester-spec-save" onClick={save} className="mt-1 h-8 px-3 text-xs border border-[#262626] hover:border-neutral-500 transition-colors duration-150">Сохранить правила</button>
      </>}
    </div>
  );
};

const Refine = ({ s, onChange }) => {
  const [txt, setTxt] = useState("");
  const go = async () => {
    try { await api.post(`/tester/strategies/${s.id}/refine`, { prompt: txt }); setTxt(""); toast("ИИ меняет стратегию…"); onChange(); } catch (e) { toast.error(errMsg(e)); }
  };
  return (
    <div className="flex gap-2">
      <input data-testid="tester-refine-input" value={txt} onChange={(e) => setTxt(e.target.value)} placeholder="Уточнить словами: «добавь фильтр ADX > 25», «только лонги»…"
        className="flex-1 h-9 bg-[#0a0a0a] border border-[#262626] px-3 text-sm outline-none focus:border-[#3b82f6]" />
      <button data-testid="tester-refine-submit" disabled={txt.trim().length < 10 || s.status === "building"} onClick={go}
        className="h-9 px-3 flex items-center gap-1.5 text-sm border border-[#262626] hover:border-neutral-500 disabled:opacity-40 transition-colors duration-150"><Wand2 className="w-4 h-4" />Изменить</button>
    </div>
  );
};

/** One strategy: rules understood by the AI, refine, JSON, run controls, the latest / chosen test. */
export const StrategyView = ({ s, onChange }) => {
  const [runs, setRuns] = useState([]);
  const [rid, setRid] = useState(null);
  const loadRuns = () => api.get("/tester/runs", { params: { strategy_id: s.id } }).then((r) => { setRuns(r.data); setRid((x) => (r.data.some((y) => y.id === x) ? x : r.data[0]?.id || null)); });
  useEffect(() => { setRid(null); loadRuns(); }, [s.id]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div className="space-y-4" data-testid="tester-view">
      <Panel title={s.name} testId="tester-rules"
        right={s.status === "building" && <span className="flex items-center gap-1.5 text-xs text-neutral-400"><Loader2 className="w-3.5 h-3.5 animate-spin" />ИИ собирает…</span>}>
        <p className="text-xs text-neutral-500 mb-3 italic" data-testid="tester-prompt">«{s.prompt}»</p>
        {s.status === "error" && <div className="text-sm text-red-400 mb-3" data-testid="tester-error">{s.error}</div>}
        {s.spec && <>
          {s.spec.summary && <p className="text-sm text-neutral-200 mb-2">{s.spec.summary}</p>}
          <ul className="space-y-1 mb-3" data-testid="tester-rule-list">{s.rules.map((r, i) => <li key={i} className="text-sm text-neutral-300 border-l-2 border-[#3b82f6]/50 pl-3">{r}</li>)}</ul>
          {s.notes && <div className="text-xs text-amber-200/80 border border-amber-500/30 bg-amber-500/5 p-2 mb-3 whitespace-pre-line" data-testid="tester-notes">{s.notes}</div>}
        </>}
        <div className="space-y-3"><Refine s={s} onChange={onChange} />{s.spec && <SpecEditor s={s} onChange={onChange} />}</div>
      </Panel>
      {s.spec && <RunControls s={s} onStarted={(id) => { setRid(id); loadRuns(); }} />}
      {runs.length > 1 && (
        <div className="flex flex-wrap gap-1.5 text-xs" data-testid="tester-runs">
          <span className="text-neutral-500 self-center">Прошлые тесты:</span>
          {runs.map((r, i) => (
            <button key={r.id} data-testid={`tester-run-${i}`} onClick={() => setRid(r.id)}
              className={`px-2 h-7 border transition-colors duration-150 ${rid === r.id ? "border-[#3b82f6] text-white" : "border-[#262626] text-neutral-400 hover:text-white"}`}>
              {new Date(r.created_at).toLocaleDateString("ru-RU")} · {r.years} г · {r.symbols.length} пар{r.in_history ? " · в истории" : ""}</button>))}
        </div>)}
      {rid && <RunResult rid={rid} onChange={loadRuns} />}
    </div>
  );
};
