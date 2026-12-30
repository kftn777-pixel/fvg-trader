import { useEffect, useState } from "react";
import { Play } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg, STRATEGIES, STRATEGY_NAMES, fmtDate, stratLabel } from "@/lib/api";
import { Panel } from "@/components/Primitives";
import { Switch } from "@/components/ui/switch";

const FIELDS = [
  ["lookback_w", "Глубина поиска W фракталов, недель", 1],
  ["frac_period", "Фрактал Williams, period", 1],
  ["min_fvg_atr", "Мин. размер FVG, ×ATR", 0.05],
  ["dev_atr", "Мин. фитиль девиации, ×ATR H4", 0.05],
  ["sl_buf_atr", "Буфер стопа, ×ATR H4", 0.05],
  ["spread_pips", "Спред, пунктов", 0.1],
  ["arm_bars", "Окно ожидания H4 FVG после триггера, свечей", 1],
  ["range_len", "Длина боковика H4, свечей", 1],
  ["be_at_r", "Безубыток при движении, R", 0.1],
];

export const EnginePanel = ({ signalSource, onSource }) => {
  const [st, setSt] = useState(null);
  const [p, setP] = useState(null);
  const load = () => api.get("/engine/status").then((r) => { setSt(r.data); setP(r.data.params); });
  useEffect(() => { load(); }, []);
  if (!p) return null;
  const save = async () => {
    try {
      const engine = { ...Object.fromEntries(FIELDS.map(([k]) => [k, Number(p[k])])), be_on: p.be_on !== false, enabled: p.enabled };
      await api.put("/settings", { engine });
      toast.success("Параметры движка сохранены");
      load();
    } catch (e) { toast.error(errMsg(e)); }
  };
  const scan = async () => {
    try {
      await api.post("/engine/observations/scan");
      toast("Поиск наблюдений запущен. Результат в журнале FVG (без ордеров)");
    } catch (e) { toast.error(errMsg(e)); }
  };
  const run = st?.last_run;
  return (
    <Panel title="Движок стратегий · бэкенд" testId="settings-engine-panel">
      <div className="flex flex-wrap items-center gap-3 mb-4">
        <span className="text-sm">Источник сигналов:</span>
        {[["backend", "Бэкенд (свечи TradingView)"], ["pine", "Pine-вебхук"]].map(([v, l]) => (
          <button key={v} data-testid={`signal-source-${v}`} onClick={() => onSource(v)}
            className={`h-8 px-3 text-xs border transition-colors ${signalSource === v ? "border-[#3b82f6] bg-[#3b82f6]/15 text-white" : "border-[#262626] text-neutral-500 hover:text-white"}`}>{l}</button>
        ))}
        <button data-testid="engine-scan-button" onClick={scan} className="ml-auto flex items-center gap-2 h-8 px-3 text-xs bg-[#3b82f6] hover:bg-blue-500 text-white rounded-sm"><Play className="w-3.5 h-3.5" />Искать сетапы (без ордеров)</button>
      </div>
      <div className="grid grid-cols-1 md:grid-cols-3 gap-x-6 gap-y-3 mb-4">
        {FIELDS.map(([k, l, step]) => { const W = k === "be_at_r" ? "div" : "label"; return (
          <W key={k} className="block">
            <span className="text-xs text-neutral-400 flex items-center justify-between gap-2">{l}
              {k === "be_at_r" && (
                <span className="flex items-center gap-1.5 text-[11px]">
                  <span className={p.be_on !== false ? "text-emerald-400" : "text-neutral-500"} data-testid="engine-be-on-label">{p.be_on !== false ? "вкл" : "выкл"}</span>
                  <Switch data-testid="engine-be-on" checked={p.be_on !== false} onCheckedChange={(v) => setP({ ...p, be_on: v })} />
                </span>)}
            </span>
            <input data-testid={`engine-${k}`} type="number" step={step} value={p[k]} onChange={(e) => setP({ ...p, [k]: e.target.value })}
              disabled={k === "be_at_r" && p.be_on === false}
              className="mt-1 w-full h-9 bg-[#0a0a0a] border border-[#262626] px-3 font-mono text-sm outline-none focus:border-[#3b82f6] disabled:opacity-40" />
          </W>
        ); })}
      </div>
      <div className="flex flex-wrap gap-4 mb-4">
        {STRATEGIES.map((s) => (
          <label key={s} className="flex items-center gap-2 text-sm">
            <Switch data-testid={`engine-enable-${s}`} checked={!!p.enabled[s]} onCheckedChange={(v) => setP({ ...p, enabled: { ...p.enabled, [s]: v } })} />
            {STRATEGY_NAMES[s]}
          </label>
        ))}
      </div>
      <div className="flex items-center gap-4">
        <button data-testid="engine-save-button" onClick={save} className="h-9 px-4 text-sm bg-[#3b82f6] hover:bg-blue-500 text-white rounded-sm">Сохранить</button>
        <div data-testid="engine-last-run" className="font-mono text-[11px] text-neutral-500">
          {run ? `Последний скан старого движка: ${fmtDate(run.at)} · пар ${run.pairs} · сетапов ${run.setups.length} · ошибок ${run.errors.length}` : "Сканов ещё не было"}
          {run?.setups?.length > 0 && <span className="text-neutral-300"> — {run.setups.map((x) => `${x.symbol} ${stratLabel(x.strategy)}: ${x.status}`).join(", ")}</span>}
        </div>
      </div>
      <p className="text-[11px] text-neutral-600 mt-3">Безубыток выключен — стоп не переносится на вход ни у новых, ни у уже открытых сделок (MT5 и Bybit); бэктест и самоанализ тоже считаются без него. Уже перенесённые стопы остаются как есть.</p>
      <p className="text-[11px] text-neutral-600 mt-1">Фоновый поиск наблюдений использует закрытые свечи H4; результаты и ошибки котировок показаны в журнале. Он не сопровождает позиции и не открывает сделки.</p>
    </Panel>
  );
};
