import { useCallback, useEffect, useRef, useState } from "react";
import { Loader2, Plus, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg, fmtDate } from "@/lib/api";
import { Panel } from "@/components/Primitives";
import { StrategyView } from "@/components/tester/StrategyView";

const EXAMPLES = [
  "Покупаю, когда цена выше 50 EMA на дневке и на H4 появляется бычий FVG; стоп за последним фракталом, тейк 3R. Продаю зеркально.",
  "RSI(14) на H4 пересекает 30 снизу вверх при цене выше EMA 200 — лонг, стоп 1.5 ATR, тейк 2R, безубыток при 1R. Только лонги.",
  "Пробой максимума 20 дневных свечей — покупка по рынку, стоп 2 ATR, выход, когда закрытие ниже EMA 20.",
];

const NewStrategy = ({ onCreated }) => {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const go = async () => {
    setBusy(true);
    try { const r = await api.post("/tester/strategies", { prompt: text }); setText(""); onCreated(r.data.id); toast("ИИ собирает стратегию…"); }
    catch (e) { toast.error(errMsg(e)); }
    setBusy(false);
  };
  return (
    <Panel title="Новая стратегия словами" testId="tester-new">
      <textarea data-testid="tester-new-prompt" value={text} onChange={(e) => setText(e.target.value)} rows={6} placeholder="Опишите правила входа, стопа, цели и выхода…"
        className="w-full bg-[#0a0a0a] border border-[#262626] p-3 text-sm outline-none focus:border-[#3b82f6] resize-y" />
      <div className="flex flex-wrap gap-1.5 mt-2">{EXAMPLES.map((x, i) => (
        <button key={i} data-testid={`tester-example-${i}`} onClick={() => setText(x)} className="text-[11px] text-neutral-400 border border-[#262626] px-2 py-1 hover:border-neutral-500 hover:text-white text-left transition-colors duration-150">пример {i + 1}</button>))}</div>
      <button data-testid="tester-new-submit" disabled={busy || text.trim().length < 10} onClick={go}
        className="mt-3 w-full h-9 flex items-center justify-center gap-2 bg-[#3b82f6] text-white text-sm hover:bg-[#2563eb] disabled:opacity-40 transition-colors duration-150">
        {busy ? <Loader2 className="w-4 h-4 animate-spin" /> : <Plus className="w-4 h-4" />}Собрать стратегию</button>
    </Panel>
  );
};

/** Saved strategies on the left, the selected one on the right; polls while the AI is building. */
export const Lab = () => {
  const [list, setList] = useState([]);
  const [sel, setSel] = useState(null);
  const timer = useRef(null);
  const load = useCallback(() => api.get("/tester/strategies").then((r) => { setList(r.data); setSel((s) => s || r.data[0]?.id || null); }).catch(() => {}), []);
  useEffect(() => { load(); return () => clearInterval(timer.current); }, [load]);
  const building = list.some((s) => s.status === "building");
  useEffect(() => { clearInterval(timer.current); if (building) timer.current = setInterval(load, 3000); }, [building, load]);
  const del = async (id) => {
    if (!window.confirm("Удалить стратегию, её тесты и добавленные в историю сделки?")) return;
    await api.delete(`/tester/strategies/${id}`); if (sel === id) setSel(null); load();
  };
  const cur = list.find((s) => s.id === sel);
  return (
    <div className="grid grid-cols-1 xl:grid-cols-[340px_1fr] gap-4 items-start">
      <div className="space-y-4">
        <NewStrategy onCreated={(id) => { setSel(id); load(); }} />
        <Panel title={`Мои стратегии · ${list.length}`} testId="tester-list">
          {!list.length && <div className="text-sm text-neutral-500">Пока пусто.</div>}
          <div className="space-y-1">{list.map((s, i) => (
            <div key={s.id} data-testid={`tester-strategy-${s.id}`} onClick={() => setSel(s.id)}
              className={`group flex items-center gap-2 px-2 py-2 cursor-pointer border transition-colors duration-150 ${sel === s.id ? "border-[#3b82f6] bg-[#3b82f6]/10" : "border-transparent hover:bg-[#1a1a1a]"}`}>
              <div className="flex-1 min-w-0">
                <div className="text-sm truncate">{s.name}</div>
                <div className="text-[10px] text-neutral-500 font-mono">{s.status === "building" ? "собирается…" : s.status === "error" ? "ошибка" : fmtDate(s.updated_at)}</div>
              </div>
              {s.status === "building" && <Loader2 className="w-3.5 h-3.5 animate-spin text-neutral-400" />}
              <button data-testid={`tester-strategy-${s.id}-delete`} onClick={(e) => { e.stopPropagation(); del(s.id); }} className="opacity-60 group-hover:opacity-100 text-neutral-500 hover:text-red-400 transition-opacity duration-150"><Trash2 className="w-3.5 h-3.5" /></button>
            </div>))}</div>
        </Panel>
      </div>
      {cur ? <StrategyView s={cur} onChange={load} /> : <div className="text-sm text-neutral-500 border border-dashed border-[#262626] p-10 text-center">Опишите стратегию слева — она появится здесь.</div>}
    </div>
  );
};
