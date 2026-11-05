import { ArrowUp, ArrowDown, ArrowLeftRight, Check, X, Clock } from "lucide-react";
import { fmtDate } from "@/lib/api";

const ADV = { hold: ["Держать", "text-neutral-200 border-neutral-600"], be: ["Стоп в безубыток", "text-sky-300 border-sky-500/50"], partial: ["Зафиксировать часть", "text-amber-300 border-amber-500/50"],
  tighten: ["Ужать стоп", "text-orange-300 border-orange-500/50"], close: ["Закрыть", "text-red-300 border-red-500/50"] };
const DIR = { up: [ArrowUp, "text-emerald-400", "bg-emerald-500"], down: [ArrowDown, "text-red-400", "bg-red-500"], flat: [ArrowLeftRight, "text-neutral-400", "bg-neutral-500"] };
const fx = (v, dg) => (v == null ? "—" : Number(v).toFixed(dg));

const Scenario = ({ s, dg, main, testId }) => {
  const [Icon, tone, bar] = DIR[s.dir];
  return (
    <div data-testid={testId} className={`grid grid-cols-[44px_1fr] gap-3 items-start ${main ? "" : "opacity-80"}`}>
      <div className="font-mono text-sm text-white text-right">{s.prob}%</div>
      <div className="space-y-1">
        <div className="h-1 bg-[#1a1a1a]"><div className={`h-1 ${bar}`} style={{ width: `${s.prob}%` }} /></div>
        <div className="flex flex-wrap items-center gap-x-2 text-sm"><Icon className={`w-3.5 h-3.5 ${tone}`} /><span className="text-neutral-100">{s.name}</span>
          {s.target != null && <span className="font-mono text-[11px] text-neutral-500">цель {fx(s.target, dg)}{s.invalid != null && ` · отмена ${fx(s.invalid, dg)}`}</span>}
        </div>
        {s.text && <div className="text-xs text-neutral-500">{s.text}</div>}
      </div>
    </div>
  );
};

const Check4h = ({ c, testId }) => {
  if (!c) return null;
  if (c.status === "pending") return <span data-testid={testId} className="text-[11px] font-mono text-neutral-500 flex items-center gap-1"><Clock className="w-3 h-3" />проверка {fmtDate(new Date(c.due_ts * 1000).toISOString())}</span>;
  if (c.status === "void") return <span data-testid={testId} className="text-[11px] font-mono text-neutral-600">не проверен (нет котировок)</span>;
  const ok = c.res.dir_ok;
  return (
    <span data-testid={testId} className={`text-[11px] font-mono flex items-center gap-1 ${ok ? "text-emerald-400" : "text-red-400"}`}>
      {ok ? <Check className="w-3 h-3" /> : <X className="w-3 h-3" />}направление {ok ? "верно" : "мимо"} · {c.res.hit ? "цель достигнута" : c.res.inv ? "сработала отмена" : "цель не достигнута"} · ход {c.res.move_atr > 0 ? "+" : ""}{c.res.move_atr} ATR
    </span>
  );
};

const Item = ({ it, testId }) => {
  const [lbl, tone] = ADV[it.advice] || ADV.hold;
  return (
    <div data-testid={testId} className="border-t border-[#1a1a1a] pt-4 space-y-3">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <span className="font-mono font-bold text-white text-base">{it.symbol}</span>
        {it.positions.map((p) => (
          <span key={p.oid} className="text-xs font-mono text-neutral-400">
            <span className={p.direction === "long" ? "text-emerald-400" : "text-red-400"}>{p.direction === "long" ? "лонг" : "шорт"}</span> · {p.strategy} · вход {fx(p.entry, it.digits)} · сейчас {fx(it.price, it.digits)}
            {p.r_now != null && <b className={p.r_now >= 0 ? "text-emerald-300" : "text-red-300"}> {p.r_now > 0 ? "+" : ""}{p.r_now}R</b>}
          </span>
        ))}
        <span className="ml-auto"><Check4h c={it.check} testId={`${testId}-check`} /></span>
      </div>
      <div className="flex flex-wrap items-start gap-3">
        <span data-testid={`${testId}-advice`} className={`text-[11px] uppercase tracking-wider font-mono border px-2 py-0.5 ${tone}`}>{lbl}</span>
        <span className="text-sm text-neutral-200 flex-1 min-w-[240px]">{it.advice_text}</span>
      </div>
      <div className="space-y-2.5">{it.scenarios.map((s, i) => <Scenario key={i} s={s} dg={it.digits} main={i === 0} testId={`${testId}-scenario-${i}`} />)}</div>
      {it.why && <p className="text-xs text-neutral-400"><span className="text-neutral-600">Почему: </span>{it.why}</p>}
      {it.news_note && <p className="text-xs text-amber-200/80"><span className="text-neutral-600">Новости: </span>{it.news_note}</p>}
    </div>
  );
};

export const RunCard = ({ r }) => {
  const paid = r.kind === "paid";
  return (
    <div data-testid={`advisor-run-${r.id}`} className={`border bg-[#0d0d0d] p-5 space-y-4 border-l-2 ${paid ? "border-[#262626] border-l-[#eab308]" : "border-[#262626] border-l-[#3b82f6]"}`}>
      <div className="flex flex-wrap items-center gap-3">
        <span className={`text-[11px] font-mono uppercase tracking-wider ${paid ? "text-[#eab308]" : "text-[#3b82f6]"}`}>{paid ? `ИИ · ${r.model_name}` : "бесплатный"}</span>
        <span className="text-xs font-mono text-neutral-500">{fmtDate(r.at)}{r.trigger === "manual" ? " · вручную" : ""}</span>
        {r.cost != null && paid && <span data-testid={`advisor-run-${r.id}-cost`} className="ml-auto text-[11px] font-mono text-neutral-400">≈ ${r.cost.toFixed(4)}{r.tokens ? ` · ${r.tokens.in}+${r.tokens.out} ток.` : ""}</span>}
      </div>
      {r.overview && <p className="text-sm text-neutral-300 italic">{r.overview}</p>}
      {(r.skipped || r.error) && <p data-testid={`advisor-run-${r.id}-warn`} className="text-xs text-amber-300">{r.skipped || r.error}</p>}
      {r.items.map((it) => <Item key={it.symbol} it={it} testId={`advisor-item-${r.id}-${it.symbol}`} />)}
    </div>
  );
};
