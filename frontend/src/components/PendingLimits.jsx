import { useCallback, useEffect, useState } from "react";
import { api, fmtPrice, fmtDate, stratLabel } from "@/lib/api";
import { Panel } from "@/components/Primitives";
import { CloseTradeButton } from "@/components/CloseTradeButton";
import { OddsCells, ODDS_HEAD } from "@/components/positions/PosOdds";
import { RankCells, RevCell, RANK_HEAD } from "@/components/positions/RankCells";

export const PendingLimits = ({ testId = "pending-limits", onOpen, tick, onChange }) => {
  const [d, setD] = useState(null);
  const load = useCallback(() => api.get("/positions/pending").then((x) => setD(x.data)).catch(() => {}), []);
  useEffect(() => {
    load();
    const id = setInterval(load, 30000);
    return () => clearInterval(id);
  }, [load, tick]);
  if (!d || !d.n) return null;
  return (
    <Panel testId={testId} title={`Лимитные ордера · ${d.n}`}>
      <div className="overflow-x-auto scroll-thin max-h-72">
        <table className="w-full text-sm" data-testid={`${testId}-table`}>
          <thead><tr className="text-left text-[10px] uppercase tracking-[0.12em] text-neutral-500 border-b border-[#262626]">
            {["Сигнал", "Пара", ...RANK_HEAD, "Стратегия", "Напр.", "Лимит", "Сейчас", "SL", "TP", ...ODDS_HEAD, "Разворот после встречного", "У брокера", ""].map((h) => <th key={h} className="px-2 py-2 font-medium whitespace-nowrap">{h}</th>)}
          </tr></thead>
          <tbody>
            {d.rows.map((p, i) => (
              <tr key={p.id} data-testid={`${testId}-row-${i}`} onClick={() => onOpen?.(p)} className={`border-b border-[#1a1a1a] ${onOpen ? "cursor-pointer hover:bg-[#1a1a1a]" : ""}`}>
                <td className="px-2 py-1.5 font-mono text-xs text-neutral-400 whitespace-nowrap">{fmtDate(p.setup_time)}</td>
                <td className="px-2 py-1.5 font-mono text-xs font-bold">{p.symbol}</td>
                <RankCells k={p.rank} testId={`${testId}-rank-${i}`} />
                <td className="px-2 py-1.5 font-mono text-xs">{stratLabel(p.strategy)}</td>
                <td className={`px-2 py-1.5 font-mono text-xs ${p.direction === "long" ? "text-emerald-400" : "text-red-400"}`}>{p.direction === "long" ? "L" : "S"}</td>
                <td className="px-2 py-1.5 font-mono text-xs">{fmtPrice(p.entry, p.symbol)}</td>
                <td className="px-2 py-1.5 font-mono text-xs text-neutral-300">{fmtPrice(p.price, p.symbol)}</td>
                <td className="px-2 py-1.5 font-mono text-xs text-red-300">{fmtPrice(p.sl, p.symbol)}</td>
                <td className="px-2 py-1.5 font-mono text-xs text-emerald-300">{fmtPrice(p.tp, p.symbol)}</td>
                <OddsCells o={p.odds} testId={`${testId}-odds-${i}`} />
                <RevCell k={p.rank} dir={p.direction} testId={`${testId}-rev-${i}`} />
                <td className="px-2 py-1.5 text-[10px] uppercase tracking-wider text-neutral-500">{p.in_broker ? "да" : "нет"}</td>
                <td className="px-2 py-1.5"><CloseTradeButton p={p} pending onDone={() => { load(); onChange?.(); }} testId={`${testId}-close-${i}`} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Panel>
  );
};
