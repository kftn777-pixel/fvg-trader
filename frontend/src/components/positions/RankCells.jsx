import { Star, StarHalf } from "lucide-react";
import { stratLabel } from "@/lib/api";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";

/** 1–5 stars by half a star; null → «мало данных». */
export const Stars = ({ v, testId, size = "w-3 h-3" }) => {
  if (v == null) return <span className="text-[10px] text-neutral-600" data-testid={testId}>мало данных</span>;
  return (
    <span className="inline-flex items-center text-amber-400" title={`${v} из 5`} data-testid={testId}>
      {[1, 2, 3, 4, 5].map((i) => (v >= i ? <Star key={i} className={`${size} fill-amber-400`} /> : v >= i - 0.5 ? <StarHalf key={i} className={`${size} fill-amber-400`} /> : <Star key={i} className={`${size} text-neutral-700`} />))}
    </span>
  );
};

const signR = (v) => `${v > 0 ? "+" : ""}${v}R`;
const tip = (x) => (x ? `${x.n} сделок · итог ${signR(x.total_r)} · в среднем ${signR(x.avg_r)} / ${Math.round(x.avg_usd).toLocaleString("ru-RU")} $ · WR ${x.wr}%` : "меньше 10 сделок в истории");

const Place = ({ x, testId }) => (
  <td className="px-2 py-1.5 font-mono text-xs whitespace-nowrap" title={tip(x)} data-testid={testId}>
    {x?.place ? <><span className="text-neutral-200">#{x.place}</span><span className="text-neutral-600">/{x.of}</span> <Stars v={x.stars} /></> : <span className="text-[10px] text-neutral-600">мало данных</span>}
  </td>
);

export const RANK_HEAD = ["Место пары", "Пара + стратегия"];

/** Places of the pair and of pair+strategy in the profitability table (Statistics → «Рейтинг пар»). */
export const RankCells = ({ k, testId }) => (<>
  <Place x={k?.pair} testId={`${testId}-pair`} />
  <Place x={k?.combo} testId={`${testId}-combo`} />
</>);

/** Reversal after the first opposite H4 FVG on this pair; «есть» — such an imbalance already formed after the entry. */
export const RevCell = ({ k, testId }) => (
  <td className="px-2 py-1.5 font-mono text-xs whitespace-nowrap" data-testid={testId}
    title={k?.rev_pct != null ? `из ${k.rev_n} сделок по паре, где после входа появился встречный H4-имбаланс, ${k.rev_pct}% закрылись в минус` : "истории по паре мало"}>
    <span className={k?.rev_pct == null ? "text-neutral-600" : k.rev_pct >= 70 ? "text-red-400" : k.rev_pct >= 50 ? "text-amber-300" : "text-emerald-400"}>{k?.rev_pct != null ? `${k.rev_pct}%` : "—"}</span>
    {k?.opp_now && <span className="ml-1 text-[10px] text-red-300 border border-red-500/40 px-1">есть</span>}
  </td>
);

const LABEL = { hold: ["Держать до цели", "text-emerald-300 border-emerald-500/50 bg-emerald-500/10"], close: ["Закрыть / ранний выход", "text-red-300 border-red-500/50 bg-red-500/10"], plan: ["По плану", "text-neutral-300 border-[#333]"] };

/** «Совет»: badge with the sum; click → factors in order of weight, each with its points. */
export const VerdictCell = ({ v, p, testId }) => {
  if (!v) return <td className="px-2 py-1.5 text-xs text-neutral-600" data-testid={testId}>—</td>;
  const [label, cls] = LABEL[v.label];
  return (
    <td className="px-2 py-1.5" onClick={(e) => e.stopPropagation()} data-testid={testId}>
      <Popover>
        <PopoverTrigger asChild>
          <button data-testid={`${testId}-btn`} className={`h-7 px-2 border text-[11px] font-mono whitespace-nowrap transition-colors duration-150 hover:brightness-125 ${cls}`}>
            {label} · {v.score > 0 ? "+" : ""}{v.score}</button>
        </PopoverTrigger>
        <PopoverContent className="w-[440px] bg-[#0e0e0e] border-[#262626] p-3" data-testid={`${testId}-pop`}>
          <div className="text-xs text-neutral-400 mb-2">{p.symbol} · {stratLabel(p.strategy)} — факторы по весу (+ держать, − закрыть)</div>
          <div className="space-y-1.5">
            {v.factors.map((f) => (
              <div key={f.key} className="grid grid-cols-[1fr_auto] gap-2 text-xs" data-testid={`${testId}-f-${f.key}`}>
                <div><span className="text-neutral-200">{f.name}</span> <span className="text-neutral-600">· вес {f.w}</span><div className="text-[11px] text-neutral-500">{f.note}</div></div>
                <div className={`font-mono font-semibold ${f.pts > 0 ? "text-emerald-400" : f.pts < 0 ? "text-red-400" : "text-neutral-500"}`}>{f.pts > 0 ? "+" : ""}{f.pts}</div>
              </div>
            ))}
          </div>
          {v.trust && <div className="mt-2 text-[11px] text-neutral-500">Верность прогнозов советника по паре {v.trust.acc}% → вес его факторов ×{v.trust.k}</div>}
          <div className="mt-2 pt-2 border-t border-[#262626] flex justify-between text-sm" data-testid={`${testId}-sum`}>
            <span className="text-neutral-300">Итог (≥ +10 держать, ≤ −10 закрыть)</span>
            <b className={v.score > 0 ? "text-emerald-400" : v.score < 0 ? "text-red-400" : "text-neutral-300"}>{v.score > 0 ? "+" : ""}{v.score}</b>
          </div>
        </PopoverContent>
      </Popover>
    </td>
  );
};
