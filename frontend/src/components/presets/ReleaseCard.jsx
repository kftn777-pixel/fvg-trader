import { useState } from "react";
import { Check, GitCompare, Pencil, RefreshCw, Table2, Trash2, Zap } from "lucide-react";
import { fmtDate } from "@/lib/api";
import { DiffList } from "@/components/presets/DiffList";
import { ReleaseMetrics } from "@/components/presets/ReleaseMetrics";
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from "@/components/ui/alert-dialog";

const Name = ({ p, onRename }) => {
  const [edit, setEdit] = useState(false);
  const [v, setV] = useState(p.name);
  const done = async () => { setEdit(false); if (v.trim() && v !== p.name) await onRename(p, v); else setV(p.name); };
  if (edit) return <input autoFocus data-testid={`preset-rename-input-${p.id}`} value={v} maxLength={60} onChange={(e) => setV(e.target.value)} onBlur={done}
    onKeyDown={(e) => { if (e.key === "Enter") done(); if (e.key === "Escape") { setV(p.name); setEdit(false); } }}
    className="h-8 w-full max-w-md bg-[#0a0a0a] border border-[#3b82f6] px-2 text-base font-semibold focus:outline-none" />;
  return (
    <button data-testid={`preset-rename-btn-${p.id}`} onClick={() => setEdit(true)} title="Переименовать" className="group flex items-center gap-2 text-left">
      <span className="font-display text-base font-bold text-white" data-testid={`preset-name-${p.id}`}>{p.name}</span>
      <Pencil className="w-3.5 h-3.5 text-neutral-600 group-hover:text-[#3b82f6] transition-colors duration-150" />
    </button>
  );
};

const btn = "flex items-center gap-1.5 h-8 px-3 text-xs border rounded-sm transition-colors duration-150 disabled:opacity-40";

const Actions = ({ p, busy, onApply, onOverwrite, onCompare, onDelete, onTable }) => (
  <div className="flex flex-wrap gap-2">
    <button data-testid={`preset-card-apply-${p.id}`} disabled={busy || p.active} onClick={() => onApply(p)} className={`${btn} border-[#3b82f6]/60 text-blue-200 hover:bg-[#3b82f6]/15`}>
      <Zap className="w-3.5 h-3.5" />Применить</button>
    <button data-testid={`preset-overwrite-${p.id}`} disabled={busy} onClick={() => onOverwrite(p)} title="Сохранить в этот релиз текущие настройки и итог бэктеста"
      className={`${btn} border-[#262626] text-neutral-300 hover:border-neutral-500`}><RefreshCw className="w-3.5 h-3.5" />Перезаписать текущими</button>
    <button data-testid={`preset-compare-${p.id}`} onClick={() => onCompare(p)} className={`${btn} border-[#262626] text-neutral-300 hover:border-neutral-500`}>
      <GitCompare className="w-3.5 h-3.5" />Сравнить</button>
    <button data-testid={`preset-table-${p.id}`} onClick={() => onTable(p)} className={`${btn} border-amber-500/40 text-amber-200 hover:bg-amber-500/10`}>
      <Table2 className="w-3.5 h-3.5" />Таблица настроек</button>
    <button data-testid={`preset-delete-${p.id}`} disabled={busy} onClick={() => onDelete(p)} className={`${btn} border-[#262626] text-neutral-500 hover:border-red-500/60 hover:text-red-300`}>
      <Trash2 className="w-3.5 h-3.5" /></button>
  </div>
);

export const ReleaseCard = ({ p, busy, onApply, onOverwrite, onCompare, onDelete, onRename, onTable }) => {
  const [all, setAll] = useState(false);
  return (
    <article data-testid={`preset-card-${p.id}`} className={`bg-[#111111] border p-4 space-y-4 fade-up ${p.active ? "border-emerald-500/50" : "border-[#262626]"}`}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <Name p={p} onRename={onRename} />
          <div className="font-mono text-[11px] text-neutral-500">
            создан {fmtDate(p.created_at)}{p.updated_at && ` · перезаписан ${fmtDate(p.updated_at)}`}{p.applied_at && ` · применён ${fmtDate(p.applied_at)}`}
          </div>
        </div>
        {p.active ? <span data-testid={`preset-active-${p.id}`} className="flex items-center gap-1 text-xs text-emerald-300 border border-emerald-500/40 bg-emerald-500/10 px-2 h-7"><Check className="w-3.5 h-3.5" />действует сейчас</span>
          : <span className="text-[11px] text-neutral-500 font-mono" data-testid={`preset-delta-${p.id}`}>отличий от текущих: {p.n_vs_current}</span>}
      </div>
      <ReleaseMetrics m={p.metrics} testId={`preset-metrics-${p.id}`} />
      <div>
        <div className="flex items-center justify-between mb-1">
          <span className="text-[11px] uppercase tracking-[0.12em] text-neutral-500">{p.prev_name ? `Что изменилось после «${p.prev_name}»` : "Первый релиз"}</span>
          {p.diff_prev.length > 6 && <button data-testid={`preset-diff-toggle-${p.id}`} onClick={() => setAll(!all)} className="text-[11px] text-[#3b82f6] hover:underline">{all ? "свернуть" : `все ${p.diff_prev.length}`}</button>}
        </div>
        {p.prev_name && <DiffList rows={p.diff_prev} limit={all ? 0 : 6} testId={`preset-diff-${p.id}`} />}
      </div>
      <Actions p={p} busy={busy} onApply={onApply} onOverwrite={onOverwrite} onCompare={onCompare} onDelete={onDelete} onTable={onTable} />
    </article>
  );
};

export const DeleteDialog = ({ p, onClose, onConfirm }) => (
  <AlertDialog open={!!p} onOpenChange={(o) => !o && onClose()}>
    <AlertDialogContent className="bg-[#0a0a0a] border-[#262626]" data-testid="preset-delete-dialog">
      <AlertDialogHeader>
        <AlertDialogTitle>Удалить релиз «{p?.name}»?</AlertDialogTitle>
        <AlertDialogDescription>Текущие настройки не изменятся, удаляется только сохранённый набор.</AlertDialogDescription>
      </AlertDialogHeader>
      <AlertDialogFooter>
        <AlertDialogCancel data-testid="preset-delete-cancel">Отмена</AlertDialogCancel>
        <AlertDialogAction data-testid="preset-delete-confirm" onClick={onConfirm} className="bg-red-600 hover:bg-red-500">Удалить</AlertDialogAction>
      </AlertDialogFooter>
    </AlertDialogContent>
  </AlertDialog>
);
