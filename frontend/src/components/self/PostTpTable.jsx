import { Fragment, useState } from "react";
import { stratLabel } from "@/lib/api";
import { sr, grpTone } from "@/components/positions/PostTpCell";

const HEAD = ["Сделок с тейком", "≥1R после тейка", "Ход: средний / медиана", "Ниже тейка", "До входа", "Через 5 дней", "Удержание: цель · до цели / БУ", "Прибавка к тейку", "Совет"];
const td = "px-2 py-1.5 font-mono text-xs whitespace-nowrap";

const Row = ({ r, name, testId, on }) => {
  const [open, setOpen] = useState(false);
  const hold = r.advice === "hold";
  return (
    <Fragment>
      <tr data-testid={testId} onClick={() => setOpen((x) => !x)} className={`border-b border-[#1a1a1a] cursor-pointer hover:bg-[#1a1a1a] transition-colors duration-150 ${r.low ? "opacity-60" : ""}`}>
        <td className={`${td} font-bold text-neutral-200`}>{name}</td>
        <td className={td}>{r.n}{r.low && <span className="ml-1 text-[10px] text-neutral-500">мало</span>}</td>
        <td className={td}><span className={`border px-1.5 ${grpTone(r.p_grp)}`} data-testid={`${testId}-p`}>{r.p_grp}%</span></td>
        <td className={td}>{sr(r.avg_post)} / {sr(r.med_post)}</td>
        <td className={td}>{r.ret_pct}%{r.ret_depth ? ` · на ${r.ret_depth}R` : ""}</td>
        <td className={td}>{r.entry_pct}%</td>
        <td className={td}>{sr(r.c5)}</td>
        <td className={td}>{r.hold ? `+${r.hold.x}R · ${r.hold.hit}% / ${r.hold.be}%` : "—"}</td>
        <td className={`${td} ${r.hold?.gain > 0 ? "text-emerald-400" : r.hold?.gain < 0 ? "text-red-400" : ""}`}>{r.hold ? sr(r.hold.gain) : "—"}</td>
        <td className={td}><span className={`px-1.5 border text-[11px] ${hold ? "text-emerald-300 border-emerald-500/50 bg-emerald-500/10" : "text-neutral-300 border-[#333]"}`} data-testid={`${testId}-advice`}>
          {hold ? "держать дальше тейка" : "закрывать на тейке"}</span>
          {on && <span className="ml-1.5 text-[10px] text-emerald-400" data-testid={`${testId}-applied`}>✓ в движке</span>}</td>
      </tr>
      {open && <tr className="border-b border-[#1a1a1a] bg-[#0c0c0c]"><td colSpan={HEAD.length + 1} className="px-3 py-2 text-xs text-neutral-300 leading-relaxed whitespace-normal" data-testid={`${testId}-text`}>{r.text}</td></tr>}
    </Fragment>
  );
};

/** Table of one level (pairs / strategies / pair × strategy); click a row → the conclusion. */
export const PostTpTable = ({ rows, kind, testId, applied = [] }) => (
  <div className="overflow-x-auto scroll-thin max-h-[520px]">
    <table className="w-full text-sm" data-testid={testId}>
      <thead className="sticky top-0 bg-[#111111] z-10"><tr className="text-left text-[10px] uppercase tracking-[0.12em] text-neutral-500 border-b border-[#262626]">
        {[kind === "strategies" ? "Стратегия" : kind === "combos" ? "Пара · стратегия" : "Пара", ...HEAD].map((h) => <th key={h} className="px-2 py-2 font-medium whitespace-nowrap">{h}</th>)}
      </tr></thead>
      <tbody>{rows.map((r, i) => (
        <Row key={`${r.symbol}${r.strategy}`} r={r} testId={`${testId}-row-${i}`} on={kind === "combos" && applied.includes(`${r.symbol}|${r.strategy}`)}
          name={kind === "strategies" ? stratLabel(r.strategy) : kind === "combos" ? `${r.symbol} · ${stratLabel(r.strategy)}` : r.symbol} />))}</tbody>
    </table>
  </div>
);
