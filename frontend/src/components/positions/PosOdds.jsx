import { useState } from "react";
import { toast } from "sonner";
import { Target, RefreshCcw } from "lucide-react";
import { api, errMsg, stratLabel } from "@/lib/api";
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from "@/components/ui/alert-dialog";

const pctTone = (v) => (v == null ? "text-neutral-500" : v >= 60 ? "text-emerald-400" : v >= 35 ? "text-amber-300" : "text-red-400");
const usd = (v) => (v == null ? "" : ` · ${v > 0 ? "+" : ""}${v.toLocaleString("ru-RU", { maximumFractionDigits: 0 })} $`);
export const ODDS_HEAD = ["До цели", "Ранний выход", "Выход R / $"];

const money = (v) => (v == null ? "—" : `${Math.round(v).toLocaleString("ru-RU")} $`);
export const SIZE_HEAD = ["Лот, $", "Тейк по цели"];

/** Position size: value and margin in $ (≈ — estimated by leverage), lots at the broker; the take to the target in R and $ with the advisor's chance. */
export const SizeCells = ({ s, ptp, testId }) => (<>
  <td className="px-2 py-1.5 font-mono text-xs whitespace-nowrap" data-testid={`${testId}-lot`}
    title={s?.margin_exact ? "залог — точный, по данным брокера" : "залог — оценка: объём ÷ плечо счёта"}>
    <div className="text-neutral-200">{money(s?.value_usd)}{s?.lots != null && <span className="text-neutral-500"> ({s.lots} лот)</span>}</div>
    <div className="text-[10px] text-neutral-500">залог {s?.margin_exact ? "" : "≈"}{money(s?.margin_usd)}</div>
  </td>
  <td className="px-2 py-1.5 font-mono text-xs whitespace-nowrap" data-testid={`${testId}-tp`} title="тейк по цели и вероятность дойти до него по истории группы (советник)">
    <div className="text-emerald-300">{s?.tp_r != null ? `+${s.tp_r}R${s.tp_usd != null ? ` · +${money(s.tp_usd)}` : ""}` : "—"}</div>
    <div className={`text-[10px] ${pctTone(ptp)}`} data-testid={`${testId}-tp-p`}>{ptp != null ? `вероятность ${ptp}%` : "вероятность —"}</div>
  </td>
</>);

/** Three Terminal cells: advisor's chance of the take, of the early exit, the exit size in R and $. */
export const OddsCells = ({ o, testId, skipTp }) => {
  const t = o ? `${o.group} · сделок в группе: ${o.n}` : "советник ещё не оценил (нет истории группы)";
  return (<>
    {!skipTp && <td className={`px-2 py-1.5 font-mono text-xs ${pctTone(o?.p_tp)}`} title={t} data-testid={`${testId}-ptp`}>{o?.p_tp != null ? `${o.p_tp}%` : "—"}</td>}
    <td className={`px-2 py-1.5 font-mono text-xs ${pctTone(o?.p_ex)}`} title={t} data-testid={`${testId}-pex`}>{o?.p_ex != null ? `${o.p_ex}%` : "—"}</td>
    <td className="px-2 py-1.5 font-mono text-xs text-sky-300 whitespace-nowrap" title={o?.exit_px ? `точка раннего выхода ${o.exit_px}` : t} data-testid={`${testId}-exit`}>
      {o?.exit_r != null ? `+${o.exit_r}R${usd(o.exit_usd)}` : "—"}</td>
  </>);
};

const Act = ({ testId, onClick, disabled, title, icon: I, label, on, tone }) => (
  <button data-testid={testId} disabled={disabled} onClick={onClick} title={title}
    className={`h-7 px-2 flex items-center gap-1 whitespace-nowrap text-[11px] font-mono border disabled:opacity-40 transition-colors duration-150 ${on ? "border-sky-500/70 text-sky-300 bg-sky-500/10" : `border-[#262626] text-neutral-400 ${tone}`}`}>
    <I className="w-3.5 h-3.5" />{label}</button>
);

/** Accept the advisor's early exit (6 closing orders around the exit point) / take it back; reverse the position by 180° with confirmation. */
export const PosActions = ({ p, onDone, testId }) => {
  const [busy, setBusy] = useState(false);
  const [ask, setAsk] = useState(false);
  const o = p.odds;
  const run = async (action) => {
    setBusy(true);
    try { toast.success((await api.post(`/poscard/${p.oid}/act`, { action })).data.message); onDone?.(); } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); setAsk(false); }
  };
  const noPos = !p.oid ? "Нет позиции у брокера — ордера выставить некуда" : null;
  return (
    <span className="flex items-center gap-1" onClick={(e) => e.stopPropagation()}>
      <Act testId={`${testId}-early`} disabled={busy || !!noPos || (!o?.exit_r && !o?.early_on)} on={o?.early_on} icon={Target} tone="hover:border-sky-500/70 hover:text-sky-300"
        label={o?.early_on ? "Отменить выход" : "Ранний выход"} onClick={() => run(o?.early_on ? "early_off" : "early_on")}
        title={noPos || (o?.early_on ? "Вернуть прежнюю сетку и тейк" : o?.exit_r ? `Принять: 6 ордеров на закрытие ±10% вокруг ${o.exit_px} (+${o.exit_r}R)` : "Советник не видит точки раннего выхода")} />
      <Act testId={`${testId}-rev`} disabled={busy || !!noPos} icon={RefreshCcw} tone="hover:border-amber-500/70 hover:text-amber-300" label="Развернуть"
        onClick={() => setAsk(true)} title={noPos || "Закрыть и открыть обратную сделку по рынку"} />
      <AlertDialog open={ask} onOpenChange={setAsk}>
        <AlertDialogContent className="bg-[#111111] border-[#262626]" data-testid={`${testId}-rev-dialog`}>
          <AlertDialogHeader>
            <AlertDialogTitle>Развернуть {p.symbol} · {stratLabel(p.strategy)} на 180°?</AlertDialogTitle>
            <AlertDialogDescription>
              Позиция {p.direction === "long" ? "лонг" : "шорт"} закроется по рынку и откроется обратная — {p.direction === "long" ? "шорт" : "лонг"}.
              {o?.rev ? " Стоп и тейк — по сигналу противоположного имбаланса (правила S3)." : " Сигнала на разворот нет: стоп на 1R от цены (риск исходной сделки), тейк на тот же R:R."}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel data-testid={`${testId}-rev-cancel`}>Отмена</AlertDialogCancel>
            <AlertDialogAction data-testid={`${testId}-rev-confirm`} onClick={() => run("rev")} className="bg-amber-600 hover:bg-amber-500 text-white">Да, развернуть</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </span>
  );
};
