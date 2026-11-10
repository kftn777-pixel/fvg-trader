import { useState } from "react";
import { toast } from "sonner";
import { Target, DoorOpen, ShieldAlert, Lock, RotateCcw, AlertTriangle, Loader2 } from "lucide-react";
import { api, errMsg, STRATEGY_NAMES } from "@/lib/api";

const DIR = { long: "лонг", short: "шорт" };
const KIND = { forex: "Форекс", metals: "Металлы", commodities: "Товары", indices: "Индексы", stocks: "Акции", crypto: "Крипто" };
const IMB = { s: "малый", m: "средний", l: "крупный" };
const pct = (p) => (p == null ? "—" : `${Math.round(p * 100)}%`);
const f = (x, dg) => (x == null ? "—" : Number(x).toFixed(dg));
const usd = (x) => (x == null ? "" : `${x > 0 ? "+" : ""}${x.toFixed(2)} $`);

const Row = ({ icon: Icon, children, testId, tone = "text-neutral-300" }) => (
  <div data-testid={testId} className={`flex gap-2 text-xs leading-relaxed ${tone}`}><Icon className="w-3.5 h-3.5 mt-0.5 shrink-0 text-neutral-500" /><div>{children}</div></div>
);

const Btn = ({ on, children, onClick, busy, testId, danger }) => (
  <button data-testid={testId} disabled={busy} onClick={onClick}
    className={`h-8 px-3 text-[11px] font-mono border transition-colors duration-150 disabled:opacity-40 ${on ? "border-emerald-500 bg-emerald-500/15 text-white" : danger ? "border-[#F23645] bg-[#F23645]/20 text-white hover:bg-[#F23645]/30" : "border-[#262626] text-neutral-300 hover:border-neutral-500"}`}>
    {on ? "✓ " : ""}{children}
  </button>
);

const group = (od) => [KIND[od.kd] || od.kd, STRATEGY_NAMES[od.st] || od.st, od.group === "g" && IMB[od.ib] ? `имбаланс ${IMB[od.ib]}` : null].filter(Boolean).join(" · ");

const Odds = ({ c }) => {
  const od = c.odds || {};
  if (!c.odds) return <div className="text-xs text-neutral-500" data-testid="poscard-no-model">История групп самоанализа ещё считается…</div>;
  if (!od.group) return <div className="text-xs text-neutral-500">Группа {group({ ...od, group: "k" })}: мало закрытых сделок для оценки.</div>;
  const a = od.acc;
  return (
    <div className="space-y-1.5">
      <div className="text-xs text-neutral-400" data-testid="poscard-group">Группа: <b className="text-white">{group(od)}</b>{c.ib_val && od.group === "g" ? ` (${c.ib_val.toFixed(2)} ATR)` : ""} · {od.n} сделок{!od.whole && Math.abs(c.r_now) >= 0.1 ? `, прошли ${c.r_now > 0 ? "+" : ""}${c.r_now}R: ${od.n_cond}` : ""}</div>
      <Row icon={Target} testId="poscard-p-tp">До тейка {f(c.tp0, c.dg)}{c.rr ? ` (+${c.rr}R)` : ""}: <b className="text-white font-mono">{pct(od.p_tp)}</b> · верность прогноза <b className="font-mono">{a.tp ?? "—"}%</b> <span className="text-neutral-600">({a.tp_n})</span></Row>
      {c.exit_r ? (
        <Row icon={DoorOpen} testId="poscard-p-exit">Ранний выход {f(c.exit_px, c.dg)} (+{c.exit_r}R): <b className="text-white font-mono">{pct(od.p_ex)}</b> · верность <b className="font-mono">{a.ex ?? "—"}%</b>
          {c.inc_exit != null && <> · доход ≈ <b className="text-emerald-400 font-mono">{usd(c.inc_exit)}</b></>}</Row>
      ) : <Row icon={DoorOpen} testId="poscard-p-exit">Ранний выход не нужен — по истории держать до тейка</Row>}
      {od.inst_false != null && <Row icon={AlertTriangle} testId="poscard-false" tone="text-amber-300/90">Ложные имбалансы {c.symbol}: {od.inst_false_n} из {od.inst_n} ({Math.round(od.inst_false * 100)}%){od.k_false !== 1 ? ` · поправка ×${od.k_false}` : ""}</Row>}
      {c.cancel_px && <Row icon={ShieldAlert} testId="poscard-cancel">Точка отмены {f(c.cancel_px, c.dg)} (−{c.cancel_r}R): 90% выигравших глубже не уходили</Row>}
    </div>
  );
};

export const PosCardPanel = ({ card, onChange, testId = "poscard" }) => {
  const [busy, setBusy] = useState(false);
  const [ask, setAsk] = useState(false);
  const c = card, st = c.state || {};
  const act = async (action) => {
    setBusy(true);
    try { const r = await api.post(`/poscard/${c.oid}/act`, { action }); toast.success(r.data.message); onChange?.(r.data.card); } catch (e) { toast.error(errMsg(e)); }
    setBusy(false);
  };
  return (
    <div data-testid={testId} className="bg-[#111111] border border-[#262626] p-4 space-y-3">
      <div className="flex items-baseline justify-between gap-2">
        <div className="text-[11px] uppercase tracking-[0.15em] text-neutral-500">Советник · позиция сейчас</div>
        {busy && <Loader2 className="w-3.5 h-3.5 animate-spin text-neutral-500" />}
      </div>
      <div className="font-mono text-xs" data-testid={`${testId}-head`}><b className="text-white">{c.symbol}</b> {DIR[c.direction]} · {c.executor} · сейчас {f(c.price, c.dg)} <span className={c.r_now >= 0 ? "text-emerald-400" : "text-[#F23645]"}>({c.r_now > 0 ? "+" : ""}{c.r_now}R{c.pnl != null ? `, ${usd(c.pnl)}` : ""})</span></div>
      <Odds c={c} />
      <div className="flex flex-wrap gap-2 pt-1">
        <Btn testId={`${testId}-early-on`} on={st.early === true} busy={busy} onClick={() => act("early_on")}>Принять ранний выход</Btn>
        <Btn testId={`${testId}-early-off`} on={st.early === false} busy={busy} onClick={() => act("early_off")}>Не принимать</Btn>
      </div>
      <div className="flex flex-wrap gap-2">
        <Btn testId={`${testId}-cancel-on`} on={st.sl_mode === "cancel"} busy={busy} onClick={() => act("cancel_on")}>Принять отмену</Btn>
        <Btn testId={`${testId}-cancel-off`} on={st.sl_mode !== "cancel" && !!st.cancel_off} busy={busy} onClick={() => act("cancel_off")}>Не принимать отмену</Btn>
        {(c.lock_px || st.sl_mode === "lock") && <Btn testId={`${testId}-lock`} on={st.sl_mode === "lock"} busy={busy} onClick={() => act("lock")}><Lock className="w-3 h-3 inline mr-1" />Стоп −10% прибыли{c.lock_px ? ` · ${f(c.lock_px, c.dg)}` : ""}</Btn>}
      </div>
      {c.rev && !st.rev_done && (
        <div className="border border-[#F23645]/40 bg-[#F23645]/5 p-3 space-y-2" data-testid={`${testId}-rev`}>
          <div className="text-xs text-neutral-300"><RotateCcw className="w-3.5 h-3.5 inline mr-1 text-[#F23645]" />Против позиции H4 FVG {c.rev.k}× имбаланса входа — {DIR[c.rev.dir]} от {f(c.rev.entry, c.dg)}, стоп {f(c.rev.sl, c.dg)}, тейк {f(c.rev.tp, c.dg)} ({c.rev.rr}R)</div>
          {ask ? (
            <div className="flex gap-2"><Btn danger testId={`${testId}-rev-yes`} busy={busy} onClick={() => { setAsk(false); act("rev"); }}>Да, развернуть</Btn><Btn testId={`${testId}-rev-no`} onClick={() => setAsk(false)}>Отмена</Btn></div>
          ) : <Btn danger testId={`${testId}-rev-ask`} busy={busy} onClick={() => setAsk(true)}>Развернуть на 180°</Btn>}
        </div>
      )}
      {st.rev_done && <div className="text-xs text-emerald-400" data-testid={`${testId}-rev-done`}>Разворот выполнен</div>}
    </div>
  );
};
