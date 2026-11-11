import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { fmtPrice, stratLabel } from "@/lib/api";

export const sr = (v) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v}R`);
export const grpTone = (p) => (p >= 60 ? "text-emerald-300 border-emerald-500/50" : p >= 40 ? "text-amber-300 border-amber-500/40" : "text-neutral-400 border-[#333]");
export const POST_HEAD = "После тейка";

const Line = ({ k, v, testId }) => (
  <div className="flex justify-between gap-3 text-xs" data-testid={testId}><span className="text-neutral-400">{k}</span><span className="font-mono text-neutral-200 text-right">{v}</span></div>
);

/** «После тейка»: chance the trade joins the group «после тейка ещё ≥1R», advice hold / close; click → history of the 5 days after the take. */
export const PostTpCell = ({ s, p, testId }) => {
  if (!s) return <td className="px-2 py-1.5 text-xs text-neutral-600" data-testid={testId} title="история считается или сделок мало">—</td>;
  const hold = s.advice === "hold";
  const both = p.odds?.p_tp != null ? Math.round((p.odds.p_tp * s.p_grp) / 100) : null;
  return (
    <td className="px-2 py-1.5" onClick={(e) => e.stopPropagation()} data-testid={testId}>
      <Popover>
        <PopoverTrigger asChild>
          <button data-testid={`${testId}-btn`} className="text-left transition-opacity duration-150 hover:opacity-80">
            <span className={`inline-block border px-1.5 font-mono text-[11px] whitespace-nowrap ${grpTone(s.p_grp)}`} data-testid={`${testId}-p`}>≥1R · {s.p_grp}%</span>
            <span className={`block text-[10px] mt-0.5 whitespace-nowrap ${hold ? "text-emerald-300" : "text-neutral-400"}`} data-testid={`${testId}-advice`}>
              {hold ? `на тейке: держать → +${s.hold.x.toFixed(1)}R` : "на тейке: закрыть"}</span>
          </button>
        </PopoverTrigger>
        <PopoverContent className="w-[440px] bg-[#0e0e0e] border-[#262626] p-3 space-y-1.5" data-testid={`${testId}-pop`}>
          <div className="text-xs text-neutral-400 mb-1">{p.symbol} · {stratLabel(p.strategy)} — что было после тейка (5 торговых дней)</div>
          <Line k="Попадёт в группу «после тейка ещё ≥1R»" v={`${s.p_grp}% если дойдёт до тейка`} testId={`${testId}-grp`} />
          {both != null && <Line k={`С учётом шанса дойти до тейка (${p.odds.p_tp}%)`} v={`${both}%`} />}
          <Line k="Ход после тейка: в среднем / медиана" v={`${sr(s.avg_post)} / ${sr(s.med_post)}`} />
          <Line k="В группе ≥1R в среднем" v={sr(s.avg_post_grp)} />
          <Line k="Возвращались ниже тейка" v={`${s.ret_pct}%${s.ret_depth ? ` · в среднем на ${s.ret_depth}R` : ""}`} />
          <Line k="Возвращались до входа" v={`${s.entry_pct}%`} />
          <Line k="Через 5 дней от тейка" v={sr(s.c5)} />
          {s.hold && <Line k={`Удержание: цель тейк +${s.hold.x}R, стоп в БУ`} v={`до цели ${s.hold.hit}% · БУ ${s.hold.be}% · ${sr(s.hold.gain)}`} />}
          <div className={`mt-2 border px-2 py-1.5 text-xs ${hold ? "border-emerald-500/50 text-emerald-200 bg-emerald-500/10" : "border-[#333] text-neutral-300"}`} data-testid={`${testId}-plan`}>
            {hold ? `Держать дальше тейка: новая цель ${fmtPrice(s.target, p.symbol)} (тейк +${s.hold.x}R), стоп перенести в безубыток ${fmtPrice(s.be_stop, p.symbol)}.`
              : `Закрывать на тейке: удержание по истории ${s.hold ? `даёт в среднем ${sr(s.hold.gain)}` : "не даёт прибавки"}.`}
          </div>
          <div className="text-[11px] text-neutral-500">Совет относится к моменту, когда цена дойдёт до тейка (колонка «Совет» — что делать сейчас). Ожидать после тейка в среднем {sr(s.avg_post)} · по истории: {s.level_ru}, {s.n} сделок с тейком{s.low ? " (мало)" : ""}</div>
        </PopoverContent>
      </Popover>
    </td>
  );
};
