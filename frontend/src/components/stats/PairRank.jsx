import { useEffect, useMemo, useState } from "react";
import { api, stratLabel } from "@/lib/api";
import { Panel } from "@/components/Primitives";
import { Stars } from "@/components/positions/RankCells";

const signR = (v) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v}R`);
const usd = (v) => (v == null ? "—" : `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(Math.round(v)).toLocaleString("ru-RU")} $`);
const tone = (v) => (v > 0 ? "text-emerald-400" : v < 0 ? "text-red-400" : "text-neutral-400");
const pct = (v) => (v == null ? "—" : `${v}%`);

const PROFIT = [["place", "Место", (x) => x.place ? `#${x.place}` : "—"], ["stars", "Рейтинг", (x) => <Stars v={x.stars} />],
  ["n", "Сделок", (x) => x.n], ["total_r", "Итог R", (x) => <span className={tone(x.total_r)}>{signR(x.total_r)}</span>],
  ["avg_r", "Средний R", (x) => <span className={tone(x.avg_r)}>{signR(x.avg_r)}</span>], ["total_usd", "Итог $", (x) => <span className={tone(x.total_usd)}>{usd(x.total_usd)}</span>],
  ["avg_usd", "Средний $", (x) => <span className={tone(x.avg_usd)}>{usd(x.avg_usd)}</span>], ["wr", "WR", (x) => pct(x.wr)]];
const STAB = [["stab_place", "Место", (x) => x.stab_place ? `#${x.stab_place}` : "—"], ["stab", "Стабильность", (x) => x.stab ?? "—"],
  ["pos_months", "Прибыльных месяцев", (x) => `${pct(x.pos_months)} из ${x.months}`], ["std_r", "Разброс R сделки", (x) => x.std_r],
  ["max_ls", "Макс. серия убытков", (x) => x.max_ls], ["wr", "WR", (x) => pct(x.wr)], ["acc_tp", "Верность советника", (x) => (x.acc_tp != null ? `${x.acc_tp}% (${x.acc_n})` : "—")],
  ["rev_pct", "Разворот после встречного", (x) => (x.rev_pct != null ? `${x.rev_pct}% · обычно ${x.loss_pct}%` : "—")], ["stars", "Рейтинг", (x) => <Stars v={x.stars} />]];
const ASC = new Set(["place", "stab_place", "std_r", "max_ls", "rev_pct"]);
const TABS = { pairs: ["Пары", PROFIT], combos: ["Пара + стратегия", PROFIT], stab: ["Стабильность и советник", STAB] };

const Head = ({ cols, sort, asc, setSort }) => (
  <thead><tr className="text-left text-[10px] uppercase tracking-[0.12em] text-neutral-500 border-b border-[#262626]">
    <th className="px-2 py-2 font-medium">Пара</th>
    {cols.map(([k, h]) => (
      <th key={k} className="px-2 py-2 font-medium whitespace-nowrap cursor-pointer hover:text-white transition-colors duration-150" onClick={() => setSort(k)} data-testid={`pairrank-sort-${k}`}>
        {h}{sort === k ? (asc ? " ▴" : " ▾") : ""}</th>))}
  </tr></thead>
);

/** Statistics: profitability places of pairs and pair+strategy (R and $), stability and the advisor's accuracy — same places as in the Terminal. */
export const PairRank = () => {
  const [d, setD] = useState(null);
  const [tab, setTab] = useState("pairs");
  const [sort, setSortKey] = useState("place");
  const [flip, setFlip] = useState(false);
  const setSort = (k) => { if (k === sort) setFlip(!flip); else { setSortKey(k); setFlip(false); } };
  useEffect(() => { api.get("/pairrank").then((r) => setD(r.data)).catch(() => {}); }, []);
  const [, cols] = TABS[tab];
  const asc = ASC.has(sort) !== flip;
  const rows = useMemo(() => {
    const xs = [...((tab === "combos" ? d?.combos : d?.pairs) || [])];
    const k = sort in Object.fromEntries(cols) ? sort : cols[0][0];
    const val = (x) => x[k] ?? (asc ? 1e12 : -1e12);
    return xs.sort((a, b) => (asc ? val(a) - val(b) : val(b) - val(a)));
  }, [d, tab, sort, cols, asc]);
  return (
    <Panel title="Рейтинг пар · бэктест + реальные сигналы" testId="pairrank-panel">
      <div className="flex flex-wrap items-center gap-2 mb-3">
        {Object.entries(TABS).map(([k, [label]]) => (
          <button key={k} data-testid={`pairrank-tab-${k}`} onClick={() => { setTab(k); setSortKey(k === "stab" ? "stab_place" : "place"); setFlip(false); }}
            className={`px-3 h-8 text-xs border transition-colors duration-150 ${tab === k ? "bg-[#3b82f6] border-[#3b82f6] text-white" : "border-[#262626] text-neutral-400 hover:text-white"}`}>{label}</button>))}
        <span className="text-[11px] text-neutral-500">Звёзды: половина — средняя сделка (R и $), половина — общий итог (R и $); от {d?.min_n ?? 10} сделок, убыточная в итоге (R или $) — не выше 2★. $ — как в «Как в автоторговле» (депозит растёт, поэтому суммы большие).</span>
      </div>
      {!d && <div className="text-xs text-neutral-500">Считаю…</div>}
      {d && (
        <div className="overflow-x-auto scroll-thin max-h-[460px]">
          <table className="w-full text-sm" data-testid={`pairrank-table-${tab}`}>
            <Head cols={cols} sort={sort} asc={asc} setSort={setSort} />
            <tbody>
              {rows.map((x, i) => (
                <tr key={`${x.symbol}|${x.strategy || ""}`} className="border-b border-[#1a1a1a] hover:bg-[#141414]" data-testid={`pairrank-row-${i}`}>
                  <td className="px-2 py-1.5 font-mono text-xs font-bold whitespace-nowrap">{x.symbol}{x.strategy && <span className="font-normal text-neutral-400"> · {stratLabel(x.strategy)}</span>}</td>
                  {cols.map(([k, , f]) => <td key={k} className="px-2 py-1.5 font-mono text-xs whitespace-nowrap">{f(x)}</td>)}
                </tr>))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
};
