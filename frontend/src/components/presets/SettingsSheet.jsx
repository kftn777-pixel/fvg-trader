import { useState } from "react";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Switch } from "@/components/ui/switch";
import { SettingsTable, useLiveTable } from "@/components/presets/SettingsTable";

const time = (s) => (s ? new Date(s).toLocaleTimeString("ru-RU") : "—");

export const SettingsSheet = ({ p, onClose }) => {
  const [onlyDiff, setOnlyDiff] = useState(false);
  const [d, err] = useLiveTable(p?.id, !!p);
  return (
    <Sheet open={!!p} onOpenChange={(o) => !o && onClose()}>
      <SheetContent side="right" className="w-full sm:max-w-6xl bg-[#0d0d0d] border-[#262626] overflow-y-auto scroll-thin" data-testid="preset-table-sheet">
        <SheetHeader>
          <SheetTitle className="font-display text-xl" data-testid="preset-table-title">{p?.name}</SheetTitle>
          <SheetDescription className="text-xs text-neutral-500">Все настройки релиза по разделам рядом с теми, что действуют сейчас (обновляется каждые 5 с), и как повышение каждого параметра влияет на итог в R и в $.</SheetDescription>
        </SheetHeader>
        <div className="flex flex-wrap items-center justify-between gap-3 mt-4 mb-3">
          <div className="font-mono text-[11px] text-neutral-500" data-testid="preset-table-status">
            {d ? <>параметров {d.n} · отличий от текущих <b className={d.n_diff ? "text-amber-300" : "text-emerald-300"}>{d.n_diff}</b> · «сейчас» на {time(d.at)}
              <span className="inline-block w-1.5 h-1.5 rounded-full bg-emerald-400 ml-2 animate-pulse align-middle" /></> : "загрузка…"}
          </div>
          <label className="flex items-center gap-2 text-xs text-neutral-300">
            <Switch data-testid="preset-table-only-diff" checked={onlyDiff} onCheckedChange={setOnlyDiff} />Только отличия
          </label>
        </div>
        {err && <p className="text-sm text-red-400">{err}</p>}
        {d && <SettingsTable d={d} onlyDiff={onlyDiff} />}
        <p className="text-[11px] text-neutral-600 mt-3">Подсказки — типичное направление влияния; точный эффект показывает бэктест («Пересчитать бэктест» и «Перезаписать текущими»). «Не сохранено» — параметр появился позже, чем сохранён релиз; при применении релиза он не меняется.</p>
      </SheetContent>
    </Sheet>
  );
};
