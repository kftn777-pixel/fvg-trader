import { useCallback, useEffect, useRef, useState } from "react";
import { Download, Upload, Undo2 } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg, fmtDate, BACKEND_URL } from "@/lib/api";
import { Panel } from "@/components/Primitives";
import { Fingerprint } from "@/components/sync/Fingerprint";
import { SectionList, fmtTotals, toggleIn } from "@/components/sync/SectionList";
import { SyncKey } from "@/components/sync/SyncKey";
import { SyncPull } from "@/components/sync/SyncPull";
import { SiteCompare } from "@/components/sync/SiteCompare";
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from "@/components/ui/alert-dialog";

const btn = "flex items-center gap-2 h-9 px-3 text-xs rounded-sm border border-[#262626] hover:border-neutral-500 disabled:opacity-40 transition-colors";
const ACTION = { import: "загружен файл", pull: "забрано с другой установки", restore: "возврат как было" };

const sum = (totals) => Object.values(totals || {}).reduce((a, t) => ({ added: a.added + (t.added || 0), updated: a.updated + (t.updated || 0), skipped: a.skipped + (t.skipped || 0) }), { added: 0, updated: 0, skipped: 0 });

const Log = ({ log, names }) => (
  <ol className="mt-3 space-y-0.5" data-testid="sync-log">{log.map((l, i) => (
    <li key={i} className="text-xs font-mono text-neutral-500">
      {fmtDate(l.at)} · {ACTION[l.action] || l.action}{l.source ? ` (${l.source})` : ""}
      {l.sections ? ` · ${l.sections.map((s) => names[s] || s).join(", ")}` : ""}{l.totals && Object.keys(l.totals).length ? ` · ${fmtTotals(sum(l.totals))}` : ""}
    </li>
  ))}</ol>
);

const FileSync = ({ st, setSt }) => {
  const [exp, setExp] = useState(st.sections.map((s) => s.key));
  const [pv, setPv] = useState(null);
  const [sel, setSel] = useState([]);
  const [busy, setBusy] = useState(false);
  const ref = useRef(null);
  const pick = async (e) => {
    const f = e.target.files?.[0];
    e.target.value = "";
    if (!f) return;
    setBusy(true);
    try {
      const fd = new FormData();
      fd.append("file", f);
      const r = await api.post("/sync/preview", fd);
      setPv(r.data); setSel(r.data.sections.map((s) => s.key));
    } catch (er) { toast.error(errMsg(er)); } finally { setBusy(false); }
  };
  const apply = async () => {
    setBusy(true);
    try { const r = await api.post("/sync/apply", { sections: sel }); setSt(r.data); toast.success(`Файл загружен: ${fmtTotals(sum(r.data.totals))}`); }
    catch (er) { toast.error(errMsg(er)); } finally { setBusy(false); setPv(null); }
  };
  return (
    <div className="border border-[#262626] p-4 space-y-3" data-testid="sync-file">
      <div className="text-[11px] uppercase tracking-[0.12em] text-neutral-500">Файлом (если установки не видят друг друга)</div>
      <SectionList items={st.sections} sel={exp} onToggle={toggleIn(setExp)} testPrefix="sync-export" />
      <div className="flex flex-wrap gap-2">
        <a data-testid="sync-export-button" href={exp.length ? `${BACKEND_URL}/api/sync/export?sections=${exp.join(",")}` : undefined} download
          className={`${btn} ${exp.length ? "" : "pointer-events-none opacity-40"}`}><Download className="w-3.5 h-3.5" />Выгрузить файл ({exp.length})</a>
        <button data-testid="sync-import-button" disabled={busy} onClick={() => ref.current?.click()} className={btn}><Upload className="w-3.5 h-3.5" />{busy ? "Обработка…" : "Загрузить файл"}</button>
        <input ref={ref} data-testid="sync-file-input" type="file" accept=".gz,.json,application/gzip" className="hidden" onChange={pick} />
      </div>
      <AlertDialog open={!!pv} onOpenChange={(o) => { if (!o) setPv(null); }}>
        <AlertDialogContent className="bg-[#0a0a0a] border-[#262626] max-w-2xl" data-testid="sync-confirm-dialog">
          <AlertDialogHeader>
            <AlertDialogTitle>Загрузить разделы из файла?</AlertDialogTitle>
            <AlertDialogDescription asChild>
              <div className="space-y-3 text-neutral-300">
                <div className="text-xs text-neutral-500">Пакет выгружен {fmtDate(pv?.bundle_at)}</div>
                {pv && <SectionList items={pv.sections.map((s) => ({ ...s, info: s.unit === "параметров" ? `${s.n} параметров` : `${s.n} записей · новых ${s.new} · совпадает ${s.existing}` }))} sel={sel} onToggle={toggleIn(setSel)} testPrefix="sync-import" />}
                <div className="text-[11px] text-neutral-500">Новые записи добавятся, совпадающие обновятся, ничего не удаляется. Перед загрузкой сохраняется резервная копия выбранных разделов.</div>
              </div>
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel data-testid="sync-cancel">Отмена</AlertDialogCancel>
            <AlertDialogAction data-testid="sync-confirm" disabled={!sel.length || busy} onClick={apply}>Загрузить ({sel.length})</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
};

export const DataSyncPanel = () => {
  const [st, setSt] = useState(null);
  const [ask, setAsk] = useState(false);
  const load = useCallback(() => api.get("/sync/status").then((r) => setSt(r.data)), []);
  useEffect(() => { load(); }, [load]);
  const restore = async () => {
    try { const r = await api.post("/sync/restore"); setSt(r.data); toast.success("Данные возвращены"); } catch (er) { toast.error(errMsg(er)); }
  };
  if (!st) return null;
  const names = Object.fromEntries(st.sections.map((s) => [s.key, s.name]));
  return (
    <Panel title="Синхронизация данных между установками" testId="sync-panel">
      <p className="text-sm text-neutral-400 mb-4 max-w-4xl">
        У каждой установки (preview и опубликованная) своя база. Перенесите бэктест, историю пробоев, правила, Vision-модели и настройки в один клик:
        на источнике создайте ключ, на приёмнике введите адрес и ключ, отметьте разделы и нажмите «Загрузить». Форвард-сделки у каждой установки свои.
      </p>
      <div className="mb-4">
        <div className="text-[11px] uppercase tracking-[0.12em] text-neutral-500 mb-1">Отпечаток этой установки</div>
        <Fingerprint fp={st.fingerprint} testId="sync-fingerprint" />
      </div>
      <div className="mb-4"><SiteCompare onDone={load} /></div>
      <div className="grid lg:grid-cols-2 gap-4">
        <SyncKey st={st} onChange={setSt} />
        <SyncPull onDone={setSt} />
      </div>
      <div className="mt-4"><FileSync st={st} setSt={setSt} /></div>
      <div className="flex flex-wrap items-center gap-3 mt-4">
        <button data-testid="sync-restore-button" disabled={!st.backup_at} onClick={() => setAsk(true)} className={`${btn} border-amber-500/50 text-amber-200`}>
          <Undo2 className="w-3.5 h-3.5" />Вернуть как было</button>
        {st.backup_at && <span data-testid="sync-backup-info" className="text-xs text-neutral-500">Резервная копия от {fmtDate(st.backup_at)} · {st.backup_sections.map((s) => names[s] || s).join(", ")}</span>}
      </div>
      {st.log.length > 0 && <Log log={st.log} names={names} />}
      <AlertDialog open={ask} onOpenChange={setAsk}>
        <AlertDialogContent className="bg-[#0a0a0a] border-[#262626]" data-testid="sync-restore-dialog">
          <AlertDialogHeader>
            <AlertDialogTitle>Вернуть данные, какими они были до последней загрузки?</AlertDialogTitle>
            <AlertDialogDescription className="text-neutral-400">Разделы «{st.backup_sections.map((s) => names[s] || s).join(", ")}» вернутся к копии от {fmtDate(st.backup_at)}. Свои ордера автоторговли этой установки не затрагиваются.</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel data-testid="sync-restore-cancel">Отмена</AlertDialogCancel>
            <AlertDialogAction data-testid="sync-restore-confirm" onClick={restore}>Вернуть</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </Panel>
  );
};
