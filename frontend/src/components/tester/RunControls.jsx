import { useEffect, useState } from "react";
import { Play } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg } from "@/lib/api";
import { Panel } from "@/components/Primitives";

const YEARS = [[0.25, "3 мес"], [0.5, "6 мес"], [1, "1 год"], [2, "2 года"], [3, "3 года"], [4, "4 года"], [5, "5 лет"]];
const GROUP_RU = { forex: "Форекс", indices: "Индексы", stocks: "Акции", commodities: "Товары", crypto: "Крипта" };
const sel = "h-9 bg-[#0a0a0a] border border-[#262626] px-2 text-sm outline-none focus:border-[#3b82f6]";

/** Symbols, period (up to 5 years) and timeframe for a history test. */
export const RunControls = ({ s, onStarted }) => {
  const [uni, setUni] = useState([]);
  const [syms, setSyms] = useState(() => JSON.parse(localStorage.getItem("tester.syms") || "[\"EURUSD\",\"GBPUSD\",\"XAUUSD\"]"));
  const [years, setYears] = useState(2);
  const [tf, setTf] = useState("");
  useEffect(() => { api.get("/tester/universe").then((r) => setUni(r.data)); }, []);
  useEffect(() => { localStorage.setItem("tester.syms", JSON.stringify(syms)); }, [syms]);
  const groups = uni.reduce((a, x) => ({ ...a, [x.group]: [...(a[x.group] || []), x.symbol] }), {});
  const flip = (x) => setSyms((v) => (v.includes(x) ? v.filter((y) => y !== x) : [...v, x].slice(0, 60)));
  const run = async () => {
    try {
      const r = await api.post(`/tester/strategies/${s.id}/run`, { symbols: syms, years, ...(tf ? { timeframe: tf } : {}) });
      toast("Тест запущен"); onStarted(r.data.run_id);
    } catch (e) { toast.error(errMsg(e)); }
  };
  return (
    <Panel title="Тест по истории" testId="tester-run-controls"
      right={<span className="text-[11px] text-neutral-500">выбрано {syms.length} · H4 ≈ до 4 лет, H1 ≈ до 1 года, D1 — все 5 лет</span>}>
      <div className="space-y-2 max-h-56 overflow-y-auto scroll-thin pr-1">
        {Object.entries(groups).map(([g, xs]) => (
          <div key={g} className="flex flex-wrap items-center gap-1">
            <button data-testid={`tester-group-${g}`} onClick={() => setSyms((v) => (xs.every((x) => v.includes(x)) ? v.filter((y) => !xs.includes(y)) : [...new Set([...v, ...xs])].slice(0, 60)))}
              className="text-[10px] uppercase tracking-wider text-neutral-500 hover:text-white w-20 text-left transition-colors duration-150">{GROUP_RU[g] || g}</button>
            {xs.map((x) => (
              <button key={x} data-testid={`tester-sym-${x}`} onClick={() => flip(x)}
                className={`px-1.5 h-6 text-[11px] font-mono border transition-colors duration-150 ${syms.includes(x) ? "border-[#3b82f6] bg-[#3b82f6]/15 text-white" : "border-[#262626] text-neutral-500 hover:text-white"}`}>{x}</button>))}
          </div>))}
      </div>
      <div className="flex flex-wrap items-center gap-2 mt-3">
        <select data-testid="tester-years" value={years} onChange={(e) => setYears(Number(e.target.value))} className={sel}>
          {YEARS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
        <select data-testid="tester-tf" value={tf} onChange={(e) => setTf(e.target.value)} className={sel}>
          <option value="">{`ТФ из правил (${s.spec.timeframe})`}</option>{["H1", "H4", "D1"].map((x) => <option key={x} value={x}>{x}</option>)}</select>
        <button data-testid="tester-clear-syms" onClick={() => setSyms([])} className="h-9 px-3 text-xs text-neutral-400 border border-[#262626] hover:text-white transition-colors duration-150">Сбросить пары</button>
        <button data-testid="tester-run" disabled={!syms.length || s.status === "building"} onClick={run}
          className="ml-auto h-9 px-5 flex items-center gap-2 bg-[#3b82f6] text-white text-sm hover:bg-[#2563eb] disabled:opacity-40 transition-colors duration-150"><Play className="w-4 h-4" />Запустить тест</button>
      </div>
    </Panel>
  );
};
