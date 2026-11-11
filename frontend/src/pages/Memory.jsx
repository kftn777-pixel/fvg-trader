import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import { Trash2, Plus, RefreshCw } from "lucide-react";
import { api, errMsg } from "@/lib/api";
import { Panel } from "@/components/Primitives";

const KINDS = [["user", "Ваши указания", "хранятся, пока вы их не удалите; учитываются в разборах и ответах"],
  ["ai", "Уроки", "раз в день в 08:00 и 20:00 МСК ИИ сводит данные и ваши указания в короткие уроки"],
  ["auto", "Из данных", "пересчитываются из рейтинга пар, точности советника и прогнозов — без ИИ"]];

const Item = ({ x, topics, onDel }) => (
  <div className="flex items-start gap-3 py-2 border-b border-[#1a1a1a] group" data-testid={`memory-item-${x.id}`}>
    <span className="text-[10px] uppercase tracking-wider text-neutral-500 border border-[#262626] px-1.5 py-0.5 shrink-0">{topics[x.topic] || x.topic}</span>
    {x.symbol && <span className="font-mono text-xs text-sky-300 shrink-0">{x.symbol}</span>}
    <span className="text-sm text-neutral-200 flex-1">{x.text}</span>
    <button data-testid={`memory-del-${x.id}`} onClick={() => onDel(x.id)} title="Удалить"
      className="opacity-40 group-hover:opacity-100 text-neutral-500 hover:text-red-400 transition-opacity duration-150"><Trash2 className="w-4 h-4" /></button>
  </div>
);

export default function Memory() {
  const [d, setD] = useState(null);
  const [text, setText] = useState("");
  const load = useCallback(() => api.get("/memory").then((r) => setD(r.data)), []);
  useEffect(() => { load(); }, [load]);
  const add = async () => {
    try { await api.post("/memory", { text }); setText(""); toast.success("Запомнил"); load(); } catch (e) { toast.error(errMsg(e)); }
  };
  const del = async (id) => { try { await api.delete(`/memory/${id}`); load(); } catch (e) { toast.error(errMsg(e)); } };
  const learn = async () => { try { const r = await api.post("/memory/learn"); toast.success(`Фактов из данных: ${r.data.n}`); load(); } catch (e) { toast.error(errMsg(e)); } };
  return (
    <div className="space-y-6" data-testid="memory-page">
      <div>
        <h1 className="text-4xl sm:text-5xl font-bold tracking-tight">Память системы</h1>
        <p className="text-sm text-neutral-500 mt-1 max-w-3xl">Чему платформа научилась — только о трейдинге и этой системе. Её читают Telegram-помощник и прогноз. В Telegram можно написать «запомни: …» или «что ты выучил».</p>
      </div>
      <div className="flex gap-2">
        <input data-testid="memory-input" value={text} onChange={(e) => setText(e.target.value)} onKeyDown={(e) => e.key === "Enter" && text.trim().length >= 5 && add()}
          placeholder="Указание системе, например: не держать NGAS через выходные" maxLength={400}
          className="flex-1 h-10 bg-[#0e0e0e] border border-[#262626] px-3 text-sm text-white outline-none focus:border-[#3b82f6] transition-colors duration-150" />
        <button data-testid="memory-add" disabled={text.trim().length < 5} onClick={add}
          className="h-10 px-4 flex items-center gap-1.5 text-sm bg-[#3b82f6] hover:bg-blue-500 text-white disabled:opacity-40 transition-colors duration-150"><Plus className="w-4 h-4" />Запомнить</button>
      </div>
      {d && KINDS.map(([k, title, hint]) => {
        const xs = d.items.filter((x) => x.kind === k);
        return (
          <Panel key={k} title={`${title} · ${xs.length}`} testId={`memory-${k}`}
            right={k === "auto" ? <button data-testid="memory-learn" onClick={learn} className="flex items-center gap-1 text-xs text-neutral-400 hover:text-white transition-colors duration-150"><RefreshCw className="w-3.5 h-3.5" />Пересчитать</button>
              : k === "ai" ? <span className="text-[11px] text-neutral-500">{d.ai_at ? `обновлено ${new Date(d.ai_at).toLocaleString("ru-RU")}` : "ещё не было"}{d.ai_error ? ` · ${d.ai_error}` : ""}</span> : null}>
            <p className="text-[11px] text-neutral-500 mb-2">{hint}</p>
            {xs.length ? xs.map((x) => <Item key={x.id} x={x} topics={d.topics} onDel={del} />) : <div className="text-xs text-neutral-600">пусто</div>}
          </Panel>
        );
      })}
    </div>
  );
}
