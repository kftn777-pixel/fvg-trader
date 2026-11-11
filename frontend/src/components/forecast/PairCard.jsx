import { ArrowUp, ArrowDown, MoveHorizontal, CalendarClock, Briefcase, Hourglass } from "lucide-react";
import { stratLabel } from "@/lib/api";

const dg = (x) => (x >= 100 ? 2 : x >= 1 ? 4 : 5);
export const fx = (x) => (x == null ? "—" : Number(x).toFixed(dg(Math.abs(x))));
const strip = (s) => (s || "").replace(/<\/?b>/g, "");
const BIAS = { up: [ArrowUp, "text-emerald-400", "вверх"], down: [ArrowDown, "text-red-400", "вниз"], flat: [MoveHorizontal, "text-neutral-400", "без знака"] };
const VOL = { "бурный": "text-red-300 border-red-500/40", "обычный": "text-neutral-300 border-[#333]", "спокойный": "text-sky-300 border-sky-500/40" };
const VERDICT = { hold: ["держать", "text-emerald-300"], close: ["закрыть", "text-red-300"], plan: ["по плану", "text-neutral-300"] };
const msk = (iso) => new Date(iso).toLocaleString("ru-RU", { timeZone: "Europe/Moscow", day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });

const RangeBar = ({ it }) => {
  const [lo, hi] = it.range;
  const pad = (hi - lo) * 0.25;
  const pct = (v) => `${Math.max(0, Math.min(100, ((v - (lo - pad)) / (hi - lo + 2 * pad)) * 100))}%`;
  return (
    <div className="relative h-6 mt-2" title={`ожидаемый диапазон ${fx(lo)} — ${fx(hi)}`}>
      <div className="absolute top-2.5 left-0 right-0 h-px bg-[#262626]" />
      <div className="absolute top-1.5 h-2 bg-sky-500/30 border border-sky-500/50" style={{ left: pct(lo), right: `calc(100% - ${pct(hi)})` }} />
      <div className="absolute top-0 w-0.5 h-5 bg-white" style={{ left: pct(it.price) }} />
      <span className="absolute -bottom-2 text-[10px] font-mono text-neutral-500" style={{ left: pct(lo) }}>{fx(lo)}</span>
      <span className="absolute -bottom-2 text-[10px] font-mono text-neutral-500 -translate-x-full" style={{ left: pct(hi) }}>{fx(hi)}</span>
    </div>
  );
};

const Learned = ({ it }) => (
  <details className="mt-2 text-[11px] text-neutral-500">
    <summary className="cursor-pointer hover:text-neutral-300 transition-colors duration-150">Чему научился по паре (проверка на последних 250 барах)</summary>
    <div className="mt-1 grid grid-cols-2 gap-x-4">
      {Object.entries(it.learned || {}).map(([k, [acc, n]]) => (
        <div key={k} className={`flex justify-between ${k === it.predictor ? "text-sky-300" : ""}`}><span>{k}</span><span className="font-mono">{acc}% · {n}</span></div>))}
    </div>
  </details>
);

/** One pair of the forecast: bias with probability, volatility, expected range, levels, news, the open positions, text in the chosen style. */
export const PairCard = ({ it, bright, testId }) => {
  const [I, cls, word] = BIAS[it.bias];
  const lv = it.levels;
  return (
    <div data-testid={testId} className={`border p-4 bg-[#0c0c0c] transition-colors duration-200 hover:border-neutral-600 ${it.open ? "border-amber-500/40" : it.limit ? "border-sky-500/40" : "border-[#262626]"}`}>
      <div className="flex items-center gap-3">
        <span className="font-mono font-bold text-lg">{it.symbol}</span>
        <span className={`flex items-center gap-1 font-mono text-sm ${cls}`} data-testid={`${testId}-bias`}><I className="w-4 h-4" />{word} · {it.p}%</span>
        <span className={`text-[10px] uppercase tracking-wider border px-1.5 py-0.5 ${VOL[it.vol]}`}>{it.vol}</span>
        {it.open && <span className="ml-auto flex items-center gap-1 text-[10px] uppercase tracking-wider text-amber-300"><Briefcase className="w-3 h-3" />открыта позиция</span>}
        {it.limit && <span data-testid={`${testId}-limit-badge`} className={`${it.open ? "" : "ml-auto "}flex items-center gap-1 text-[10px] uppercase tracking-wider text-sky-300`}><Hourglass className="w-3 h-3" />лимитный ордер</span>}
      </div>
      <RangeBar it={it} />
      {bright ? <p className="mt-4 text-sm text-neutral-200 leading-relaxed" data-testid={`${testId}-text`}>{strip(it.bright)}</p> : (
        <ul className="mt-4 space-y-1 text-xs text-neutral-300 font-mono" data-testid={`${testId}-text`}>{it.strict.map((s) => <li key={s}>· {s}</li>)}</ul>)}
      {bright && (
        <div className="mt-2 text-[11px] text-neutral-500 font-mono break-words">
          уровни: {fx(lv.prev_l)} / {fx(lv.prev_h)}{lv.fvg_up && ` · FVG ↑ ${fx(lv.fvg_up[0])}–${fx(lv.fvg_up[1])}`}{lv.fvg_dn && ` · FVG ↓ ${fx(lv.fvg_dn[0])}–${fx(lv.fvg_dn[1])}`}
        </div>)}
      {bright && it.news.length > 0 && (
        <div className="mt-2 space-y-0.5">{it.news.slice(0, 3).map((e) => (
          <div key={e.at + e.title} className={`flex items-center gap-1.5 text-[11px] ${e.imp === "high" ? "text-red-300" : "text-amber-200"}`}>
            <CalendarClock className="w-3 h-3" />{msk(e.at)} · {e.ccy} · {e.title}</div>))}</div>)}
      {bright && it.positions.map((p) => {
        const [v, vc] = VERDICT[p.verdict] || ["—", "text-neutral-500"];
        return (
          <div key={p.strategy + p.direction} className="mt-2 text-xs font-mono text-neutral-400 border-t border-[#1f1f1f] pt-2">
            {stratLabel(p.strategy)} {p.direction === "long" ? "лонг" : "шорт"} · {p.float_r != null ? `${p.float_r > 0 ? "+" : ""}${p.float_r}R` : ""} · совет <span className={vc}>{v}{p.score != null && ` (${p.score > 0 ? "+" : ""}${p.score})`}</span>
            {p.p_tp != null && ` · тейк ${p.p_tp}%`}{p.rev_now != null && ` · разворот ${p.rev_now}%`}
          </div>);
      })}
      {bright && (it.limits || []).map((l, i) => (
        <div key={`${l.strategy}${l.entry}`} data-testid={`${testId}-limit-${i}`} className="mt-2 text-xs font-mono text-neutral-400 border-t border-[#1f1f1f] pt-2">
          {stratLabel(l.strategy)} лимит {l.direction === "long" ? "лонг" : "шорт"} · вход {fx(l.entry)}{l.dist_atr != null && ` · ${l.dist_atr} ATR`} · <span className={l.in_range ? "text-emerald-300" : "text-neutral-500"}>{l.in_range ? "в диапазоне дня" : "вне диапазона"}</span>
          {l.p_tp != null && ` · тейк ${l.p_tp}%`}
        </div>))}
      {bright && it.note && <div className="mt-2 text-[11px] text-amber-300">{it.note}</div>}
      <Learned it={it} />
    </div>
  );
};
