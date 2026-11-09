import { useEffect, useState } from "react";
import { ChevronDown, ChevronRight, History, RotateCcw } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg } from "@/lib/api";
import { fmtVal } from "@/components/presets/DiffList";
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from "@/components/ui/alert-dialog";

const dd = (d) => d.split("-").reverse().join(".");

const Change = ({ r }) => (
  <li className="text-[11px] font-mono text-neutral-400">{r.label}: {r.list
    ? <>{r.added.length > 0 && <span className="text-emerald-300">+{r.added.length} </span>}{r.removed.length > 0 && <span className="text-red-300">−{r.removed.length}</span>}</>
    : <><span className="text-neutral-500">{fmtVal(r.key, r.from)}</span> → <span className="text-white">{fmtVal(r.key, r.to)}</span></>}</li>
);

const Day = ({ x, onRoll }) => {
  const [open, setOpen] = useState(false);
  return (
    <div data-testid={`day-${x.day}`} className={`border-b border-[#1a1a1a] py-2.5 ${x.current ? "bg-emerald-500/[0.04]" : ""}`}>
      <div className="flex flex-wrap items-center gap-3">
        <button onClick={() => setOpen(!open)} disabled={!x.n_changes} className="flex items-center gap-1 font-mono text-sm font-bold text-white w-28 disabled:cursor-default" data-testid={`day-toggle-${x.day}`}>
          {x.n_changes ? (open ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronRight className="w-3.5 h-3.5" />) : <span className="w-3.5" />}{dd(x.day)}</button>
        <span className="text-[10px] font-mono text-neutral-500 border border-[#262626] px-1.5">{x.src_ru}</span>
        <span className="flex-1 min-w-[240px] text-xs text-neutral-300" data-testid={`day-brief-${x.day}`}>{x.brief}</span>
        {x.current ? <span className="text-[10px] font-mono text-emerald-300" data-testid={`day-current-${x.day}`}>действует сейчас</span>
          : <span className="text-[10px] font-mono text-neutral-500">отличий от текущих: {x.n_vs_current}</span>}
        <button data-testid={`day-rollback-${x.day}`} disabled={x.current} onClick={() => onRoll(x)}
          className="flex items-center gap-1 h-7 px-2.5 text-[11px] border border-[#262626] text-neutral-300 hover:border-amber-500/60 hover:text-amber-200 disabled:opacity-30 transition-colors duration-150">
          <RotateCcw className="w-3 h-3" />Откатить</button>
      </div>
      {open && <ul className="mt-2 ml-8 space-y-0.5">{x.changes.map((r) => <Change key={r.key} r={r} />)}{x.n_changes > x.changes.length && <li className="text-[11px] text-neutral-600">ещё {x.n_changes - x.changes.length}…</li>}</ul>}
    </div>
  );
};

export const DayHistory = ({ reload, onDone }) => {
  const [items, setItems] = useState(null);
  const [ask, setAsk] = useState(null);
  const load = () => api.get("/settings-days").then((r) => setItems(r.data.items)).catch((e) => toast.error(errMsg(e)));
  useEffect(() => { load(); }, [reload]);
  const roll = async () => {
    const x = ask;
    setAsk(null);
    try {
      const r = (await api.post(`/settings-days/${x.day}/rollback`)).data;
      toast.success(`Настройки откатены на ${dd(x.day)}`, { description: `${r.changed} изменений${r.backup ? " · прежние сохранены в «Наборах»" : ""}${r.rerun ? " · бэктест пересчитывается (≈3 мин)" : ""}` });
      load(); onDone?.();
    } catch (e) { toast.error(errMsg(e)); }
  };
  if (!items) return <div className="font-mono text-xs text-neutral-500 animate-pulse">загрузка истории…</div>;
  return (
    <div data-testid="day-history">
      <p className="text-xs text-neutral-500 mb-2 flex items-center gap-2"><History className="w-3.5 h-3.5" />Одна версия на день — последняя за день. Прошлые дни восстановлены из бэктестов и релизов, дальше — автоснимок каждые 5 минут при изменениях.</p>
      {items.map((x) => <Day key={x.day} x={x} onRoll={setAsk} />)}
      <AlertDialog open={!!ask} onOpenChange={(o) => !o && setAsk(null)}>
        <AlertDialogContent className="bg-[#111111] border-[#262626]" data-testid="day-rollback-dialog">
          <AlertDialogHeader>
            <AlertDialogTitle>Откатить настройки на {ask && dd(ask.day)}?</AlertDialogTitle>
            <AlertDialogDescription>Текущие настройки сохранятся релизом в «Наборах». Будет изменено параметров: {ask?.n_vs_current}.{ask && !ask.has_bo ? " Параметры пробоев за этот день не записаны — их не трогаем." : ""}</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel data-testid="day-rollback-cancel">Отмена</AlertDialogCancel>
            <AlertDialogAction data-testid="day-rollback-confirm" onClick={roll} className="bg-amber-500 text-black hover:bg-amber-400">Откатить</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
};
