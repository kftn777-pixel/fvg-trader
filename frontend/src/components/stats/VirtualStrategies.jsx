import { useCallback, useEffect, useState } from "react";
import { Play } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg, fmtDate } from "@/lib/api";
import { Panel, Metric } from "@/components/Primitives";
import { VsEquity, VS_COLORS } from "@/components/stats/VsEquity";

const sg = (v) => `${v > 0 ? "+" : ""}${v}`;
const inputCls = "w-20 h-8 bg-[#0a0a0a] border border-[#262626] px-2 font-mono text-xs text-white outline-none focus:border-[#3b82f6]";

const Card = ({ s, i }) => (
  <div data-testid={`vs-card-${i}`} className="border border-[#262626] p-4 space-y-3">
    <div className="text-sm font-medium" style={{ color: VS_COLORS[i] }}>{s.name}</div>
    <div className="grid grid-cols-3 gap-3">
      <Metric testId={`vs-card-${i}-return`} label="Доходность" value={`${sg(s.return_pct)}%`} tone={s.return_pct >= 0 ? "text-emerald-400" : "text-red-400"} sub={`итог ${s.final}`} />
      <Metric testId={`vs-card-${i}-dd`} label="Макс. просадка" value={`${s.max_dd_pct}%`} />
      <Metric testId={`vs-card-${i}-trades`} label="Сделок" value={s.taken} sub={`из ${s.signals}`} />
      <Metric testId={`vs-card-${i}-winrate`} label="Винрейт" value={`${s.metrics.winrate}%`} />
      <Metric testId={`vs-card-${i}-pf`} label="Profit factor" value={s.metrics.pf} />
      <Metric testId={`vs-card-${i}-r`} label="Сумма R" value={sg(s.metrics.total_r)} />
    </div>
  </div>
);

const Num = ({ testId, value, onChange, step }) => <input data-testid={testId} type="number" step={step} value={value} onChange={(e) => onChange(e.target.value)} className={inputCls} />;

const Controls = ({ d, onRun, reload }) => {
  const [buf, setBuf] = useState(d.cfg.buf_pct);
  const [tp, setTp] = useState(d.cfg.tp_mult);
  const [base, setBase] = useState(d.base_buf_pct);
  const run = async () => {
    try { await api.put("/vstrat/config", { buf_pct: Number(buf), tp_mult: Number(tp) }); await onRun(); } catch (e) { toast.error(errMsg(e)); reload(); }
  };
  const saveBase = async () => {
    try { await api.put("/settings", { engine: { sl_buf_atr: Number(base) / 100 } }); toast.success(`Стоп основной стратегии: +${base}% ATR — для новых сигналов и следующего бэктеста`); reload(); } catch (e) { toast.error(errMsg(e)); }
  };
  return (
    <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
      <div className="space-y-2" data-testid="vs-mirror-controls">
        <div className="text-[11px] uppercase tracking-[0.15em] text-neutral-500">Зеркальная стратегия</div>
        <div className="flex flex-wrap items-center gap-2 text-xs text-neutral-400">
          Стоп за ближайшим зеркальным фракталом H4 + <Num testId="vs-buf" value={buf} onChange={setBuf} step="5" />% ATR · тейк <Num testId="vs-tp" value={tp} onChange={setTp} step="0.5" />× стоп
          <button data-testid="vs-run" disabled={d.running} onClick={run} className="flex items-center gap-1.5 h-8 px-3 text-xs bg-[#3b82f6] hover:bg-blue-500 disabled:opacity-50 text-white"><Play className="w-3.5 h-3.5" />{d.running ? (d.stage || "считаю…") : "Пересчитать"}</button>
        </div>
        <p className="text-[11px] text-neutral-600">Вход там же и тогда же, что у основной, но в обратную сторону. Лучший стоп подбирается для каждого инструмента (запас 0–100% ATR) по итогу в деньгах при вашем риске. Риск %, лимиты сделок и «Исполнение как у брокера» — как у основной.</p>
      </div>
      <div className="space-y-2" data-testid="vs-base-controls">
        <div className="text-[11px] uppercase tracking-[0.15em] text-neutral-500">Стоп основной стратегии</div>
        <div className="flex flex-wrap items-center gap-2 text-xs text-neutral-400">
          Увеличить стоп-лосс на + <Num testId="vs-base-buf" value={base} onChange={setBase} step="5" />% ATR H4
          <button data-testid="vs-base-save" onClick={saveBase} className="h-8 px-3 text-xs border border-[#3b82f6]/60 text-sky-300 hover:border-sky-400">Применить к основной</button>
        </div>
        <p className="text-[11px] text-neutral-600">Это «Буфер стопа» движка: реальные сигналы и автоторговля начнут ставить стоп дальше. Чтобы увидеть эффект в статистике, перезапустите бэктест движка.</p>
      </div>
    </div>
  );
};

const PerSymbol = ({ rows, fixed }) => (
  <div className="overflow-x-auto scroll-thin max-h-96">
    <table className="w-full text-xs" data-testid="vs-per-symbol">
      <thead><tr className="text-[10px] uppercase tracking-wider text-neutral-500 text-left">
        {["Инструмент", "Сделок", "Лучший запас", "Средний стоп", "Итог (лучший)", `Итог (+${fixed}% ATR)`].map((h) => <th key={h} className="pb-2 font-medium">{h}</th>)}
      </tr></thead>
      <tbody>{rows.map((p) => (
        <tr key={p.symbol} className="border-t border-[#1a1a1a]" data-testid={`vs-row-${p.symbol}`}>
          <td className="py-1.5 font-mono">{p.symbol.split(":").pop()}</td>
          <td className="font-mono">{p.trades}</td>
          <td className="font-mono text-amber-300">{p.best_buf == null ? "—" : `+${p.best_buf}% ATR`}</td>
          <td className="font-mono">{p.avg_stop_atr != null ? `${p.avg_stop_atr} ATR` : "—"}</td>
          <td className={`font-mono ${p.best_money >= 0 ? "text-emerald-400" : "text-red-400"}`}>{sg(p.best_money)}</td>
          <td className={`font-mono ${p.fixed_money >= 0 ? "text-emerald-400" : "text-red-400"}`}>{sg(p.fixed_money)}</td>
        </tr>
      ))}</tbody>
    </table>
  </div>
);

export const VirtualStrategies = () => {
  const [d, setD] = useState(null);
  const load = useCallback(() => api.get("/vstrat").then((r) => setD(r.data)).catch(() => {}), []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { if (!d?.running) return undefined; const id = setInterval(load, 3000); return () => clearInterval(id); }, [d?.running, load]);
  const run = async () => { await api.post("/vstrat/run"); toast("Расчёт тестовых стратегий запущен"); load(); };
  useEffect(() => { if (d && !d.result && !d.running) run(); }, [d]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!d) return null;
  const r = d.result;
  return (
    <div className="space-y-4" data-testid="virtual-strategies">
      <Panel title="Тестовые стратегии · только расчёт, ордера не отправляются" testId="vs-panel">
        <Controls key={`${d.cfg.buf_pct}-${d.cfg.tp_mult}-${d.base_buf_pct}`} d={d} onRun={run} reload={load} />
        {r?.cfg && (r.cfg.buf_pct !== d.cfg.buf_pct || r.cfg.tp_mult !== d.cfg.tp_mult) && <div data-testid="vs-stale" className="text-xs text-amber-300 mt-3">Настройки изменены — нажмите «Пересчитать», результаты ниже для +{r.cfg.buf_pct}% ATR · тейк {r.cfg.tp_mult}×.</div>}
        {r?.at && <div className="font-mono text-[11px] text-neutral-500 mt-3" data-testid="vs-meta">расчёт {fmtDate(r.at)} · депозит {r.deposit} · риск {r.risk_pct}% · издержки брокера {r.costs ? "учтены" : "выкл"}{r.error ? ` · ошибка: ${r.error}` : ""}</div>}
      </Panel>
      {r?.strategies && (
        <>
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">{r.strategies.map((s, i) => <Card key={s.name} s={s} i={i} />)}</div>
          <Panel title="Кривая капитала · основная и зеркальные" testId="vs-equity-panel"><VsEquity strategies={r.strategies} deposit={r.deposit} height={340} /></Panel>
          <Panel title="Лучший стоп по инструментам · зеркальная" testId="vs-per-symbol-panel">
            <p className="text-[11px] text-neutral-500 mb-2" data-testid="vs-per-symbol-note">Итог по инструменту — все его зеркальные сделки при фиксированном риске, без лимитов портфеля. Карточки и кривая капитала считаются по правилам автоторговли: часть сделок пропускается (пара занята, лимит открытых, дневной стоп), поэтому итоги могут отличаться. Лучший стоп подобран на этой же истории — это оценка сверху, на новых данных результат обычно хуже.</p>
            <PerSymbol rows={r.per_symbol} fixed={r.cfg.buf_pct} />
          </Panel>
        </>
      )}
    </div>
  );
};
