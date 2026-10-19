import { useState } from "react";
import { Plus, X, RotateCcw } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg } from "@/lib/api";
import { Panel } from "@/components/Primitives";

const Chip = ({ sym, name, onRemove }) => (
  <span data-testid={`watch-chip-${sym}`} className="inline-flex items-center gap-1.5 border border-[#262626] px-2 py-1 font-mono text-[11px] hover:border-neutral-500 transition-colors">
    {name !== sym.split(":").pop() ? <><span className="text-neutral-200">{name}</span><span className="text-neutral-600">{sym}</span></> : sym}
    {onRemove ? <button data-testid={`watch-remove-${sym}`} onClick={() => onRemove(sym)} className="text-neutral-500 hover:text-red-400"><X className="w-3 h-3" /></button>
      : <span className="text-[9px] text-sky-400/70" title="Инструмент группы CFD Bybit — выключается переключателем группы">CFD</span>}
  </span>
);

export const Watchlist = ({ cfg, onSave }) => {
  const [t, setT] = useState("");
  const [busy, setBusy] = useState(false);
  const fx = cfg.symbols.filter((s) => !s.includes(":"));
  const other = cfg.symbols.filter((s) => s.includes(":"));
  const remove = (sym) => onSave({ symbols: cfg.symbols.filter((x) => x !== sym) });
  const add = async () => {
    const v = t.trim().toUpperCase();
    if (!v) return;
    if (cfg.symbols.includes(v)) return toast("Уже в списке");
    setBusy(true);
    try {
      const r = await api.post("/breakouts/check", null, { params: { ticker: v } });
      await onSave({ symbols: [...cfg.symbols, v] });
      toast.success(`${v} добавлен · цена ${r.data.last}`);
      setT("");
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  return (
    <Panel title={`Инструменты сканера · ${cfg.symbols.length}`} testId="breakout-watchlist"
      right={<button data-testid="watch-reset" onClick={() => onSave({ symbols: cfg.defaults })} className="flex items-center gap-1 text-xs text-neutral-400 hover:text-white"><RotateCcw className="w-3 h-3" />По умолчанию</button>}>
      <div className="flex gap-2 mb-4">
        <input data-testid="watch-add-input" value={t} onChange={(e) => setT(e.target.value)} onKeyDown={(e) => e.key === "Enter" && add()}
          placeholder="Любой тикер TradingView: OANDA:XAGUSD, CAPITALCOM:US500, BINANCE:BTCUSDT, NYMEX:CL1!"
          className="flex-1 h-9 bg-[#0a0a0a] border border-[#262626] px-3 text-sm font-mono focus:border-[#3b82f6] outline-none" />
        <button data-testid="watch-add-button" disabled={busy} onClick={add} className="flex items-center gap-1.5 h-9 px-4 text-sm bg-[#3b82f6] hover:bg-blue-500 text-white rounded-sm disabled:opacity-50">
          <Plus className="w-4 h-4" />{busy ? "Проверка…" : "Добавить"}
        </button>
      </div>
      <div className="text-[11px] uppercase tracking-[0.15em] text-neutral-500 mb-2">Товары, индексы и свои · {other.length}</div>
      <div className="flex flex-wrap gap-1.5 mb-4">{other.map((s) => <Chip key={s} sym={s} name={cfg.names?.[s] || s} onRemove={(cfg.group_symbols || []).includes(s) ? null : remove} />)}</div>
      <div className="text-[11px] uppercase tracking-[0.15em] text-neutral-500 mb-2">Форекс и золото (OANDA) · {fx.length}</div>
      <div className="flex flex-wrap gap-1.5">{fx.map((s) => <Chip key={s} sym={s} name={s} onRemove={remove} />)}</div>
    </Panel>
  );
};
