import { useCallback, useEffect, useState } from "react";
import { api, fmtDate } from "@/lib/api";
import { Panel } from "@/components/Primitives";
import { PositionActions } from "@/components/autotrade/PositionActions";

const px = (v, d) => (v == null ? "—" : Number(v).toFixed(d || 5));

export const AdvisorPositions = ({ tick }) => {
  const [d, setD] = useState(null);
  const load = useCallback(() => api.get("/advisor/positions").then((r) => setD(r.data)).catch(() => setD(null)), []);
  useEffect(() => { load(); const t = setInterval(load, 10000); return () => clearInterval(t); }, [load, tick]);
  if (!d || !d.positions.length) return null;
  return (
    <Panel title="Открытые позиции и лимиты MT5 · ручное закрытие" testId="advisor-positions"
      right={!d.partial_ok && <span className="text-[11px] text-amber-300">частичное закрытие — с советником MT5 v8 (у вас v{d.ea_ver || "?"})</span>}>
      <table className="w-full text-xs">
        <thead><tr className="text-[10px] uppercase tracking-wider text-neutral-500 text-left">
          {["Открыта", "Инструмент", "Сторона", "Статус", "Вход", "SL", "TP", "Лот", "Плав. P/L", ""].map((h) => <th key={h} className="pb-2 font-medium">{h}</th>)}
        </tr></thead>
        <tbody>{d.positions.map((o) => (
          <tr key={o.oid} className="border-t border-[#1a1a1a]" data-testid={`advisor-pos-${o.oid}`}>
            <td className="py-2 font-mono text-neutral-400">{fmtDate(o.created_at)}</td>
            <td className="font-mono font-bold text-sm">{(o.symbol || "").split(":").pop()}</td>
            <td className={o.direction === "long" ? "text-emerald-400" : "text-red-400"}>{o.direction === "long" ? "LONG" : "SHORT"}</td>
            <td className="text-neutral-400">{o.status === "filled" ? "в позиции" : "лимит"}{o.partial ? " · частично" : ""}{o.cmd_pending ? <span className="block text-[10px] text-amber-300">команда отправлена</span> : null}</td>
            <td className="font-mono">{px(o.entry, o.digits)}</td><td className="font-mono">{px(o.sl, o.digits)}</td><td className="font-mono">{px(o.tp, o.digits)}</td>
            <td className="font-mono">{o.lots || "—"}</td>
            <td className={`font-mono ${(o.float_pnl || 0) >= 0 ? "text-emerald-300" : "text-red-300"}`}>{o.float_pnl != null ? o.float_pnl.toFixed(2) : "—"}</td>
            <td className="text-right"><PositionActions o={o} partialOk={d.partial_ok} onDone={load} /></td>
          </tr>
        ))}</tbody>
      </table>
    </Panel>
  );
};
