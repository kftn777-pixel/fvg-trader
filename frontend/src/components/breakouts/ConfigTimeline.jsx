import { useCallback, useEffect, useState } from "react";
import { CalendarClock } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg, fmtDate } from "@/lib/api";
import { Panel } from "@/components/Primitives";
import { ru } from "date-fns/locale";
import { Calendar } from "@/components/ui/calendar";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from "@/components/ui/alert-dialog";

const MODES = { market: "по рынку", near: "лимит·ближний", mid: "лимит·середина", far: "лимит·дальний" };
const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

const sum = (p) => {
  const e = p.entry || {};
  const f = p.filters || {};
  return `вход ${MODES[e.entry_mode] || e.entry_mode} · FVG ≥${e.fvg_min_atr} ATR · ${e.fvg_index === 2 ? "2-й" : "1-й"} FVG · буфер SL ${e.sl_buffer_atr} · ожидание ${e.max_wait} · `
    + `R:R ≥${f.min_rr} · типы ${(f.kinds || []).length} · фаз выкл. ${(f.phases_off || []).length} · откл. инструментов ${(p.muted || []).length}`;
};

export const ConfigTimeline = ({ onChanged, tick }) => {
  const [d, setD] = useState(null);
  const [date, setDate] = useState(iso(new Date()));
  const [pick, setPick] = useState(false);
  const [ask, setAsk] = useState(false);
  const load = useCallback(() => api.get("/breakouts/config-history").then((r) => setD(r.data)), []);
  useEffect(() => { load(); }, [load, tick]);
  const restore = async () => {
    try {
      const r = await api.post("/breakouts/restore", null, { params: { date } });
      toast(`Настройки возвращены на ${date}${r.data.earliest ? " (раньше записей нет — взято самое раннее состояние)" : ""}${r.data.entry_changed ? " · история пересчитывается" : ""}`);
      await load(); onChanged();
      if (r.data.entry_changed) setTimeout(onChanged, 5000);
    } catch (e) { toast.error(errMsg(e)); }
  };
  if (!d) return null;
  return (
    <Panel title="Таймлайн настроек пробоев · возврат на дату" testId="config-timeline"
      right={<div className="flex items-center gap-2">
        <Popover open={pick} onOpenChange={setPick}>
          <PopoverTrigger asChild>
            <button data-testid="restore-date-input" className="h-8 bg-[#0a0a0a] border border-[#262626] px-3 text-xs font-mono text-neutral-200 hover:border-neutral-500">{date.split("-").reverse().join(".")}</button>
          </PopoverTrigger>
          <PopoverContent className="w-auto p-0 bg-[#0a0a0a] border-[#262626]" align="end" data-testid="restore-date-calendar">
            <Calendar locale={ru} weekStartsOn={1} mode="single" selected={new Date(`${date}T12:00:00`)} disabled={{ after: new Date() }}
              onSelect={(d) => { if (d) { setDate(iso(d)); setPick(false); } }} />
          </PopoverContent>
        </Popover>
        <button data-testid="restore-date-button" disabled={!date} onClick={() => setAsk(true)} className="flex items-center gap-2 h-8 px-3 text-xs rounded-sm border border-amber-500/60 text-amber-200 hover:bg-amber-500/10 disabled:opacity-40">
          <CalendarClock className="w-3.5 h-3.5" />Вернуть настройки на дату…
        </button>
      </div>}>
      <div className="grid lg:grid-cols-2 gap-6">
        <div>
          <div className="text-[11px] uppercase tracking-[0.15em] text-neutral-500 mb-2">Изменения настроек</div>
          <ol className="space-y-2 max-h-80 overflow-y-auto scroll-thin pr-2" data-testid="timeline-snapshots">
            {d.snapshots.map((s, i) => (
              <li key={s.at} data-testid={`timeline-snapshot-${i}`} className="border-l-2 border-[#3b82f6]/60 pl-3">
                <div className="text-xs"><span className="font-mono text-neutral-400">{fmtDate(s.at)}</span> · <span className="text-white">{s.reason}</span>{i === 0 && <span className="ml-2 text-[10px] text-emerald-400">действует</span>}</div>
                <div className="text-[11px] text-neutral-500">{sum(s.params)}</div>
              </li>
            ))}
          </ol>
        </div>
        <div>
          <div className="text-[11px] uppercase tracking-[0.15em] text-neutral-500 mb-2">Журнал возвратов</div>
          {!d.rollbacks.length ? <div className="text-sm text-neutral-500">Возвратов на дату ещё не было</div> : (
            <ol className="space-y-2 max-h-80 overflow-y-auto scroll-thin pr-2" data-testid="timeline-rollbacks">
              {d.rollbacks.map((r, i) => (
                <li key={r.id} data-testid={`timeline-rollback-${i}`} className="border-l-2 border-amber-500/60 pl-3 text-xs">
                  <span className="font-mono text-neutral-400">{fmtDate(r.at)}</span> · возврат на <span className="text-white">{r.date}</span> (состояние от {fmtDate(r.snapshot_at)}{r.earliest ? ", самое раннее" : ""})
                  {r.packages_rolled_back > 0 && ` · откатано пакетов: ${r.packages_rolled_back}`}
                  <div className="text-[11px] text-neutral-500">было: {sum(r.from)}</div>
                </li>
              ))}
            </ol>
          )}
        </div>
      </div>
      <AlertDialog open={ask} onOpenChange={setAsk}>
        <AlertDialogContent className="bg-[#0a0a0a] border-[#262626]" data-testid="restore-confirm-dialog">
          <AlertDialogHeader>
            <AlertDialogTitle>Вернуть настройки на {date}?</AlertDialogTitle>
            <AlertDialogDescription>Параметры входа, фильтры и отключённые инструменты станут такими, какими они были на конец этого дня. Пакеты, применённые позже, будут помечены как откатанные. Действие записывается в журнал и само может быть отменено возвратом на другую дату.</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel data-testid="restore-cancel">Отмена</AlertDialogCancel>
            <AlertDialogAction data-testid="restore-confirm" onClick={restore}>Вернуть</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </Panel>
  );
};
