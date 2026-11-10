import { useCallback, useEffect, useRef, useState } from "react";
import { FlaskConical } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg } from "@/lib/api";
import { Panel } from "@/components/Primitives";
import { SaveBar } from "@/components/presets/SaveBar";
import { PresetButtons } from "@/components/presets/PresetButtons";
import { ReleaseCard, DeleteDialog } from "@/components/presets/ReleaseCard";
import { ComparePanel } from "@/components/presets/ComparePanel";
import { SettingsSheet } from "@/components/presets/SettingsSheet";
import { PureMode } from "@/components/presets/PureMode";
import { DayHistory } from "@/components/presets/DayHistory";
import { PresetSync } from "@/components/presets/PresetSync";

const useAction = (load) => {
  const [busy, setBusy] = useState(false);
  const run = async (fn, ok) => {
    setBusy(true);
    try { const r = await fn(); toast.success(typeof ok === "function" ? ok(r.data) : ok); await load(); return true; } catch (e) { toast.error(errMsg(e)); return false; } finally { setBusy(false); }
  };
  return [busy, run];
};

export default function Presets() {
  const [d, setD] = useState(null);
  const [del, setDel] = useState(null);
  const [table, setTable] = useState(null);
  const [cmp, setCmp] = useState({ a: null, b: "current" });
  const [tick, setTick] = useState(0);
  const ref = useRef(null);
  const load = useCallback(() => api.get("/presets").then((r) => { setD(r.data); setTick((x) => x + 1); }).catch((e) => toast.error(errMsg(e))), []);
  useEffect(() => { load(); }, [load]);
  const [busy, run] = useAction(load);
  const items = d?.items || [];
  const ok = (x) => (x === "current" || items.some((p) => p.id === x) ? x : null);
  const ca = ok(cmp.a) || items[0]?.id || "current";
  const cb = ok(cmp.b) || "current";
  const apply = (p) => run(() => api.post(`/presets/${p.id}/apply`), (r) => `Применён «${r.name}» · изменено параметров: ${r.changed}`);
  const compare = (p) => { setCmp({ a: p.id, b: "current" }); ref.current?.scrollIntoView({ behavior: "smooth" }); };
  const backtest = () => run(() => api.post("/backtest/run", null, { params: { bars: 3000 } }), "Бэктест запущен — после него перезапишите релиз, чтобы обновить итог");
  return (
    <div className="space-y-6">
      <div className="flex items-end justify-between flex-wrap gap-4">
        <div>
          <h1 className="font-display font-bold tracking-tight text-3xl sm:text-4xl lg:text-5xl">Наборы настроек</h1>
          <p className="text-neutral-500 text-sm mt-2 max-w-2xl">Релизы основной стратегии: параметры движка, отключённые пары и связки, группы инструментов, правила автоторговли и условия бэктеста. Кнопка набора применяет его сразу.</p>
        </div>
        <button data-testid="preset-backtest-btn" onClick={backtest} disabled={busy}
          className="flex items-center gap-2 h-9 px-4 text-sm border border-[#262626] text-neutral-300 hover:border-[#3b82f6] hover:text-white rounded-sm transition-colors duration-150 disabled:opacity-50">
          <FlaskConical className="w-4 h-4" />Пересчитать бэктест
        </button>
      </div>
      <PureMode onChange={load} />
      <Panel title="Синхронизация превью ↔ сайт" testId="preset-sync-panel"><PresetSync onDone={load} /></Panel>
      <Panel title="Сохранить текущие настройки" testId="preset-save-panel">
        <SaveBar busy={busy} onSave={(name) => run(() => api.post("/presets", { name }), (r) => `Релиз «${r.name}» сохранён`)} />
      </Panel>
      <Panel title={`Наборы · ${items.length}`} testId="preset-buttons-panel">
        {d ? <PresetButtons items={items} onApply={apply} busy={busy} /> : <div className="text-sm text-neutral-500">Загрузка…</div>}
      </Panel>
      <Panel title="Откат по дням" testId="preset-days-panel"><DayHistory reload={tick} onDone={load} /></Panel>
      {items.length > 0 && <div ref={ref}><ComparePanel items={items} a={ca} b={cb} onA={(a) => setCmp((c) => ({ ...c, a }))} onB={(b) => setCmp((c) => ({ ...c, b }))} tick={tick} /></div>}
      <div className="space-y-3" data-testid="preset-history">
        <h2 className="text-[11px] uppercase tracking-[0.15em] text-neutral-500">История релизов по датам</h2>
        {items.map((p) => (
          <ReleaseCard key={p.id} p={p} busy={busy} onApply={apply} onCompare={compare} onDelete={setDel} onTable={setTable}
            onOverwrite={(x) => run(() => api.post(`/presets/${x.id}/overwrite`), `«${x.name}» перезаписан текущими настройками`)}
            onRename={(x, name) => run(() => api.patch(`/presets/${x.id}`, { name }), (r) => `Переименовано в «${r.name}»`)} />
        ))}
      </div>
      <SettingsSheet p={table} onClose={() => setTable(null)} />
      <DeleteDialog p={del} onClose={() => setDel(null)} onConfirm={() => { const x = del; setDel(null); run(() => api.delete(`/presets/${x.id}`), `Релиз «${x.name}» удалён`); }} />
    </div>
  );
}
