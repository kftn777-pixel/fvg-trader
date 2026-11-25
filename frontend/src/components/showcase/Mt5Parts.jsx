import { useState } from "react";
import { Panel, RValue } from "@/components/Primitives";

const money = (v, cur = "") => (v == null ? "—" : `${v > 0 ? "+" : ""}${v.toLocaleString("ru-RU", { maximumFractionDigits: 2 })}${cur ? ` ${cur}` : ""}`);
const th = "px-2 py-1.5 font-normal text-right";
const SLICES = [["symbol", "Пары"], ["strategy", "Стратегии"], ["hour", "Часы входа, МСК"], ["weekday", "Дни"], ["direction", "Направление"]];
const DIR = { long: "лонг", short: "шорт" };
const AUTO = { tp: "тейк", sl: "стоп", be: "безубыток", open: "ещё шла бы" };

export const GroupTable = ({ rows, first, testId, cur }) => (
  <table className="w-full min-w-[520px] text-sm" data-testid={testId}>
    <thead><tr className="text-[11px] uppercase tracking-wider text-neutral-500 text-left border-b border-[#262626]">
      <th className="px-2 py-1.5 font-normal">{first}</th><th className={th}>Сделок</th><th className={th}>Прибыль</th><th className={th}>R</th><th className={th}>Винрейт</th><th className={th}>PF</th>
    </tr></thead>
    <tbody>{rows.map((r, i) => (
      <tr key={r.key} data-testid={`${testId}-row-${i}`} className="border-b border-[#1a1a1a]">
        <td className="px-2 py-1.5">{DIR[r.key] || r.key}</td><td className="px-2 text-right font-mono text-xs">{r.n}</td>
        <td className={`px-2 text-right font-mono text-xs ${r.profit > 0 ? "text-emerald-400" : r.profit < 0 ? "text-red-400" : ""}`}>{money(r.profit, cur)}</td>
        <td className="px-2 text-right text-xs"><RValue r={r.r} /></td><td className="px-2 text-right font-mono text-xs">{r.winrate}%</td>
        <td className="px-2 text-right font-mono text-xs">{r.pf}</td>
      </tr>))}</tbody>
  </table>
);

export const Slices = ({ by, cur }) => {
  const [tab, setTab] = useState("symbol");
  return (
    <Panel title="Где счёт зарабатывает и теряет" testId="mt5-slices" right={
      <div className="flex flex-wrap border border-[#262626]">{SLICES.map(([k, l]) => (
        <button key={k} data-testid={`mt5-slice-${k}`} onClick={() => setTab(k)}
          className={`px-2.5 h-7 text-xs transition-colors duration-150 ${tab === k ? "bg-[#eab308] text-black" : "text-neutral-400 hover:text-white"}`}>{l}</button>))}</div>}>
      <div className="max-h-96 overflow-auto scroll-thin">
        {by[tab]?.length ? <GroupTable rows={by[tab]} first={SLICES.find((x) => x[0] === tab)[1]} testId={`mt5-slice-${tab}-table`} cur={cur} />
          : <div className="text-sm text-neutral-500">Нет закрытых сделок MT5.</div>}
      </div>
    </Panel>
  );
};

export const Advice = ({ items, cur }) => (
  <Panel title="Как поднять прибыль — советы по истории сделок" testId="mt5-advice">
    {!items.length ? <div className="text-sm text-neutral-500">Явных потерь не видно — сделок пока мало или всё работает как задумано.</div> : (
      <ol className="space-y-3">{items.map((a, i) => (
        <li key={`${a.kind}${i}`} data-testid={`mt5-advice-${i}`} className="flex gap-3 items-start">
          <span className="font-mono text-xs text-[#eab308] w-5 shrink-0 pt-0.5">{String(i + 1).padStart(2, "0")}</span>
          <span className="text-sm text-neutral-200 leading-relaxed flex-1">{a.text}</span>
          {a.gain_r > 0 && <span className="shrink-0 font-mono text-xs text-emerald-400 border border-emerald-500/30 px-2 py-0.5" data-testid={`mt5-advice-${i}-gain`}>
            +{a.gain_r}R{a.gain_usd ? ` ≈ ${money(a.gain_usd, cur).replace("+", "")}` : ""}</span>}
        </li>))}</ol>)}
    <p className="text-[11px] text-neutral-600 mt-4">Оценка выигрыша — сколько дали бы те же сделки, если бы совету следовали в прошлом. На малой выборке это ориентир, а не гарантия.</p>
  </Panel>
);

export const ManualTable = ({ rows }) => (
  <div className="max-h-96 overflow-auto scroll-thin">
    <table className="w-full min-w-[720px] text-xs" data-testid="mt5-manual-table">
      <thead><tr className="text-neutral-500 text-left border-b border-[#262626]">{["Закрыта", "Пара", "Стратегия", "Сторона", "Где", "Вручную", "Сам сигнал", "Разница"].map((h) => <th key={h} className="px-2 py-1.5 font-normal">{h}</th>)}</tr></thead>
      <tbody>{rows.map((x, i) => (
        <tr key={x.id} data-testid={`mt5-manual-row-${i}`} className="border-b border-[#1a1a1a]">
          <td className="px-2 py-1.5 font-mono">{new Date(x.closed).toLocaleDateString("ru-RU")}</td><td className="px-2">{x.symbol}</td><td className="px-2">{x.strategy}</td>
          <td className={`px-2 ${x.direction === "long" ? "text-emerald-400" : "text-red-400"}`}>{DIR[x.direction]}</td><td className="px-2 text-neutral-400">{x.where}</td>
          <td className="px-2"><RValue r={x.manual_r} /></td>
          <td className="px-2">{x.auto ? <><RValue r={x.auto_r} /> <span className="text-neutral-500">{AUTO[x.auto]}</span></> : <span className="text-neutral-600">нет данных</span>}</td>
          <td className={`px-2 font-mono ${x.delta > 0 ? "text-emerald-400" : x.delta < 0 ? "text-red-400" : "text-neutral-500"}`}>{x.delta == null ? "—" : `${x.delta > 0 ? "+" : ""}${x.delta}R`}</td>
        </tr>))}</tbody>
    </table>
  </div>
);
