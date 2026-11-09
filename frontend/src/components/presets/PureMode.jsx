import { useEffect, useState } from "react";
import { Power } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg, fmtDate } from "@/lib/api";
import { Switch } from "@/components/ui/switch";
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from "@/components/ui/alert-dialog";

const OFF_LIST = "отключённые связки и пары, свои стопы и потолки тейков, сетку закрытия, цель W фрактал, «По графику», защиту маржи, фото-фильтр ИИ, фильтры и правила пробоев";

export const PureMode = ({ onChange, testId = "pure-mode" }) => {
  const [st, setSt] = useState(null);
  const [ask, setAsk] = useState(null);
  const [busy, setBusy] = useState(false);
  const load = () => api.get("/pure").then((r) => setSt(r.data)).catch(() => {});
  useEffect(() => { load(); }, []);
  const go = async () => {
    setBusy(true);
    try {
      const r = (await api.post("/pure", { on: ask })).data;
      setSt(r);
      toast.success(ask ? "«Чистый движок» включён — бэктест пересчитывается" : "Прежние настройки возвращены — бэктест пересчитывается",
        { description: `${r.n_changes} изменений${ask && r.release_saved ? " · копия сохранена в «Наборах»" : ""}` });
      onChange?.();
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); setAsk(null); }
  };
  if (!st) return null;
  return (
    <div data-testid={testId} className={`border p-4 flex flex-wrap items-center gap-4 transition-colors duration-200 ${st.on ? "border-amber-500/60 bg-amber-500/[0.07]" : "border-[#262626] bg-[#111111]"}`}>
      <Power className={`w-5 h-5 ${st.on ? "text-amber-400" : "text-neutral-500"}`} />
      <div className="flex-1 min-w-[260px]">
        <div className="font-semibold text-white">Сбросить всё · «Чистый движок»</div>
        <p className="text-xs text-neutral-400 mt-0.5">{st.on
          ? `Включён ${fmtDate(st.at)}: движок и пробои торгуют как при первом запуске (${st.n_changes} настроек сброшено). Выключите — всё вернётся как было.`
          : `Выключает всё созданное поверх движка: ${OFF_LIST}. Движок и пробои остаются с исходными параметрами. Повторное нажатие возвращает всё обратно.`}</p>
      </div>
      <label className="flex items-center gap-2 text-xs text-neutral-300">
        <span className={st.on ? "text-amber-300 font-semibold" : ""}>{st.on ? "Включён" : "Выключен"}</span>
        <Switch data-testid={`${testId}-switch`} checked={st.on} disabled={busy || st.bt_running} onCheckedChange={(v) => setAsk(v)} />
      </label>
      <AlertDialog open={ask !== null} onOpenChange={(o) => !o && setAsk(null)}>
        <AlertDialogContent className="bg-[#111111] border-[#262626]" data-testid={`${testId}-dialog`}>
          <AlertDialogHeader>
            <AlertDialogTitle>{ask ? "Включить «Чистый движок»?" : "Вернуть прежние настройки?"}</AlertDialogTitle>
            <AlertDialogDescription>{ask
              ? `Текущие настройки сохранятся в «Наборах» и в точной копии. Будут выключены: ${OFF_LIST}. Новые сделки пойдут по исходному движку; бэктест пересчитается (≈3 мин).`
              : "Все настройки вернутся к состоянию до включения режима; изменения, сделанные в режиме, заменятся прежними. Бэктест пересчитается (≈3 мин)."}</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel data-testid={`${testId}-cancel`}>Отмена</AlertDialogCancel>
            <AlertDialogAction data-testid={`${testId}-confirm`} onClick={go} className="bg-amber-500 text-black hover:bg-amber-400">{ask ? "Сбросить" : "Вернуть"}</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
};
