import { useState } from "react";
import { Panel, RValue } from "@/components/Primitives";

const TABS = [["symbol", "Пары"], ["direction", "Направление"], ["year", "Годы"], ["weekday", "Дни"], ["hour", "Часы"], ["outcome", "Исходы"]];
const th = "px-2 py-1.5 font-normal text-right";

const Rows = ({ rows, first, testId }) => (
  <table className="w-full text-sm" data-testid={testId}>
    <thead><tr className="text-[11px] uppercase tracking-wider text-neutral-500 text-left border-b border-[#262626]">
      <th className="px-2 py-1.5 font-normal">{first}</th><th className={th}>N</th><th className={th}>Винрейт</th><th className={th}>Ожид.</th><th className={th}>PF</th><th className={th}>Итог</th>
    </tr></thead>
    <tbody>{rows.map((r, i) => (
      <tr key={`${r.slice || ""}${r.key}`} data-testid={`${testId}-row-${i}`} className="border-b border-[#1a1a1a]">
        <td className="px-2 py-1.5">{r.slice && <span className="text-neutral-500 text-xs mr-1.5">{r.slice}</span>}{r.key}</td>
        <td className="px-2 text-right font-mono text-xs">{r.n}</td><td className="px-2 text-right font-mono text-xs">{r.winrate}%</td>
        <td className="px-2 text-right font-mono text-xs">{r.expectancy}</td><td className="px-2 text-right font-mono text-xs">{r.pf}</td>
        <td className="px-2 text-right text-xs"><RValue r={r.total_r} /></td>
      </tr>))}</tbody>
  </table>
);

export const SideTable = ({ title, rows, testId }) => (
  <Panel title={title} testId={testId}>
    {rows.length ? <Rows rows={rows} first="Срез" testId={`${testId}-table`} /> : <div className="text-sm text-neutral-500">Нет срезов с достаточной выборкой.</div>}
  </Panel>
);

export const SliceTabs = ({ slices }) => {
  const [tab, setTab] = useState("symbol");
  const tabs = TABS.filter(([k]) => slices[k]);
  return (
    <Panel title="Разрезы" testId="tester-slices" right={
      <div className="flex border border-[#262626]">{tabs.map(([k, l]) => (
        <button key={k} data-testid={`tester-slice-${k}`} onClick={() => setTab(k)}
          className={`px-2.5 h-7 text-xs transition-colors duration-150 ${tab === k ? "bg-[#3b82f6] text-white" : "text-neutral-400 hover:text-white"}`}>{l}</button>))}</div>}>
      <div className="max-h-80 overflow-y-auto scroll-thin"><Rows rows={slices[tab] || []} first={TABS.find((x) => x[0] === tab)[1]} testId={`tester-slice-${tab}-table`} /></div>
    </Panel>
  );
};
