import { useEffect, useState } from "react";
import { Upload } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg, STRATEGIES, STRATEGY_NAMES } from "@/lib/api";
import { Panel } from "@/components/Primitives";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";

export default function ImportCsv() {
  const [pairs, setPairs] = useState([]);
  const [symbol, setSymbol] = useState("EURUSD");
  const [strategy, setStrategy] = useState("auto");
  const [risk, setRisk] = useState("");
  const [file, setFile] = useState(null);
  const [res, setRes] = useState(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { api.get("/settings").then((r) => setPairs(r.data.pairs)); }, []);

  const submit = async () => {
    if (!file) return toast.error("Выберите CSV файл");
    const fd = new FormData();
    fd.append("file", file);
    fd.append("symbol", symbol);
    if (strategy !== "auto") fd.append("strategy", strategy);
    if (risk) fd.append("risk_amount", risk);
    setBusy(true);
    try {
      const r = await api.post("/import/csv", fd);
      setRes(r.data);
      toast.success(`Импортировано ${r.data.inserted} сделок`);
    } catch (e) { toast.error(errMsg(e)); }
    setBusy(false);
  };

  return (
    <div className="space-y-6 max-w-4xl">
      <div>
        <h1 className="font-display font-bold tracking-tight text-3xl sm:text-4xl lg:text-5xl">Импорт CSV</h1>
        <p className="text-neutral-500 text-sm mt-2">Strategy Tester → List of trades → Export. По одному файлу на пару.</p>
      </div>
      <div className="grid grid-cols-1 md:grid-cols-[1fr_320px] gap-4">
        <Panel title="Файл" testId="import-panel">
          <label data-testid="csv-dropzone" className="flex flex-col items-center justify-center h-44 border border-dashed border-[#262626] hover:border-[#3b82f6] cursor-pointer transition-colors duration-200">
            <Upload className="w-6 h-6 text-neutral-500 mb-2" />
            <span className="text-sm">{file ? file.name : "Выберите CSV из TradingView"}</span>
            <input data-testid="csv-file-input" type="file" accept=".csv,text/csv" className="hidden" onChange={(e) => setFile(e.target.files?.[0] || null)} />
          </label>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 mt-4">
            <div>
              <div className="text-xs text-neutral-500 mb-1">Пара</div>
              <Select value={symbol} onValueChange={setSymbol}>
                <SelectTrigger data-testid="import-symbol-select" className="h-9 font-mono text-xs"><SelectValue /></SelectTrigger>
                <SelectContent className="bg-[#111111]">{pairs.map((p) => <SelectItem key={p} value={p} className="font-mono text-xs">{p}</SelectItem>)}</SelectContent>
              </Select>
            </div>
            <div>
              <div className="text-xs text-neutral-500 mb-1">Стратегия</div>
              <Select value={strategy} onValueChange={setStrategy}>
                <SelectTrigger data-testid="import-strategy-select" className="h-9 text-xs"><SelectValue /></SelectTrigger>
                <SelectContent className="bg-[#111111]">
                  <SelectItem value="auto" className="text-xs">Авто (по Signal)</SelectItem>
                  {STRATEGIES.map((s) => <SelectItem key={s} value={s} className="text-xs">{STRATEGY_NAMES[s]}</SelectItem>)}
                </SelectContent>
              </Select>
            </div>
            <div>
              <div className="text-xs text-neutral-500 mb-1">1R в валюте счёта</div>
              <input data-testid="import-risk-input" value={risk} onChange={(e) => setRisk(e.target.value)} placeholder="авто: медиана убытка"
                className="w-full h-9 bg-[#0a0a0a] border border-[#262626] px-3 font-mono text-xs outline-none focus:border-[#3b82f6]" />
            </div>
          </div>
          <button data-testid="import-submit-button" onClick={submit} disabled={busy}
            className="mt-4 w-full h-10 bg-[#3b82f6] hover:bg-blue-500 active:scale-[0.99] text-white text-sm rounded-sm transition-[background-color,transform] duration-150 disabled:opacity-50">
            {busy ? "Импорт…" : "Импортировать"}
          </button>
          {res && (
            <div data-testid="import-result" className="mt-4 font-mono text-xs border border-emerald-500/30 bg-emerald-500/5 p-3 text-emerald-300">
              Разобрано {res.parsed} · добавлено {res.inserted} · дубликатов {res.duplicates} · 1R = {Number(res.risk_amount).toFixed(2)}
            </div>
          )}
        </Panel>
        <Panel title="Как это работает">
          <ul className="text-xs text-neutral-400 space-y-2 list-disc pl-4">
            <li>Строки Entry/Exit группируются по «Trade #».</li>
            <li>Стратегия и фаза берутся из Signal: <code className="text-neutral-200">S1_L_corr</code>, <code className="text-neutral-200">S3_S_trend_frac</code>.</li>
            <li>Суффикс <code className="text-neutral-200">_frac</code> — тейк по фракталу, иначе фиксированный.</li>
            <li>R = прибыль / 1R. Если 1R не указан — медиана убыточных сделок.</li>
            <li>Повторный импорт того же файла не создаёт дублей.</li>
          </ul>
        </Panel>
      </div>
    </div>
  );
}
