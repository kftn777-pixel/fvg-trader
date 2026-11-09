import { useEffect, useRef, useState } from "react";
import { FlaskConical } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg, fmtDate } from "@/lib/api";
import { Panel } from "@/components/Primitives";
import { ExecCosts } from "@/components/ExecCosts";
import { BtVision } from "@/components/BtVision";

const CostSummary = ({ last }) => {
  const cs = last?.cost_summary;
  if (!cs || !last.costs?.enabled) return null;
  return (
    <div data-testid="backtest-cost-summary" className="font-mono text-[11px] text-neutral-400 mt-2">
      Исполнение как у брокера: депозит {last.costs.deposit} · риск {last.costs.risk_pct}% · задержка {last.costs.delay_s} с ·
      издержки в среднем <span className="text-amber-300">−{cs.avg_cost_r}R</span>/сделку ·
      пропущено по мин. лоту <span data-testid="backtest-skipped-lot" className="text-amber-300">{cs.skipped_lot}</span>
      {cs.avg_comm_r > 0 && <> · комиссия −{cs.avg_comm_r}R ({cs.comm_money} всего{cs.comm_mt5 ? `, из истории MT5: ${cs.comm_mt5}` : ""})</>}
      {cs.avg_swap_r !== undefined && cs.avg_swap_r !== 0 && <> · своп {cs.avg_swap_r > 0 ? "+" : ""}{cs.avg_swap_r}R ({cs.swap_money} всего)</>}
      {cs.pnl != null && <> · итог <span className={cs.pnl >= 0 ? "text-emerald-400" : "text-red-400"}>{cs.pnl > 0 ? "+" : ""}{cs.pnl}</span> в валюте счёта</>}
      {cs.no_spec?.length > 0 && <span className="block text-neutral-600">без данных брокера (спред движка, лот не проверялся): {cs.no_spec.join(", ")}</span>}
      {last.sources && <span className="block text-neutral-600">источники свечей: {Object.entries(last.sources).map(([k, v]) => `${k} ${v}`).join(" · ")}</span>}
    </div>
  );
};

export const BacktestPanel = ({ onDone, onShow }) => {
  const [st, setSt] = useState(null);
  const [bars, setBars] = useState(3000);
  const timer = useRef(null);
  const load = () => api.get("/backtest/status").then((r) => {
    setSt((prev) => {
      if (prev?.running && !r.data.running) onDone?.();
      return r.data;
    });
    return r.data;
  });
  useEffect(() => {
    load();
    return () => clearInterval(timer.current);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useEffect(() => {
    clearInterval(timer.current);
    if (st?.running) timer.current = setInterval(load, 3000);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [st?.running]);
  const start = async () => {
    try {
      await api.post("/backtest/run", null, { params: { bars } });
      toast("Бэктест запущен");
      setTimeout(load, 800);
    } catch (e) { toast.error(errMsg(e)); }
  };
  const last = st?.last;
  const pct = last ? Math.round((last.done / last.total) * 100) : 0;
  return (
    <Panel title="Бэктест движка · все пары" testId="backtest-panel"
      right={st?.trades > 0 && <button data-testid="backtest-show-button" onClick={onShow} className="text-xs text-[#3b82f6] hover:underline">Показать в матрице →</button>}>
      <div className="flex flex-wrap items-center gap-3">
        <label className="text-xs text-neutral-400">Свечей H4
          <select data-testid="backtest-bars-select" value={bars} onChange={(e) => setBars(Number(e.target.value))}
            className="ml-2 h-8 bg-[#0a0a0a] border border-[#262626] px-2 font-mono text-xs">
            {[1500, 3000, 5000].map((b) => <option key={b} value={b}>{`${b} (~${Math.round((b * 4) / 24 / 30)} мес.)`}</option>)}
          </select>
        </label>
        <button data-testid="backtest-run-button" onClick={start} disabled={st?.running}
          className="flex items-center gap-2 h-9 px-4 text-sm bg-[#3b82f6] hover:bg-blue-500 text-white rounded-sm disabled:opacity-50">
          <FlaskConical className="w-4 h-4" />{st?.running ? "Идёт бэктест…" : "Запустить бэктест"}
        </button>
        <span data-testid="backtest-status" className="font-mono text-[11px] text-neutral-500">
          {last ? `${last.status === "running" ? (last.stage || "идёт") : last.status === "done" ? "готово" : last.status === "failed" ? `ошибка: ${last.error}` : last.status} · ${last.done}/${last.total} пар · сделок ${st.trades} · ${fmtDate(last.started)}` : "ещё не запускался"}
        </span>
      </div>
      <CostSummary last={last} />
      <div className="mt-3"><ExecCosts testId="backtest-costs" /></div>
      <BtVision onChanged={onDone} />
      {st?.running && <div className="h-1.5 bg-[#1a1a1a] mt-3"><div data-testid="backtest-progress" className="h-1.5 bg-[#3b82f6] transition-[width] duration-500" style={{ width: `${pct}%` }} /></div>}
      {last && Object.keys(last.errors || {}).length > 0 && <div className="text-xs text-red-400 mt-2">Ошибки: {Object.keys(last.errors).join(", ")}</div>}
      <p className="text-[11px] text-neutral-600 mt-3">Пошагово по закрытым свечам H4 с теми же правилами, что и живой движок (без заглядывания вперёд). Лимит риска на валюту и Telegram в бэктесте не применяются. Результаты попадают в источник «Бэктест»; предыдущий прогон движка заменяется, импорт CSV не трогается.</p>
    </Panel>
  );
};
