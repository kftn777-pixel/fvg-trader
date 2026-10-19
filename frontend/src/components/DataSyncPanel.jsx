import { useCallback, useEffect, useRef, useState } from "react";
import { Download, Upload, Undo2 } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg, fmtDate, BACKEND_URL } from "@/lib/api";
import { Panel } from "@/components/Primitives";
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from "@/components/ui/alert-dialog";

const sg = (v) => `${v > 0 ? "+" : ""}${v}R`;
const SET_RU = { engine: "движок (стратегии, блокировки, стопы, трейлинг)", breakout: "пробои (фильтры, правила, вход, отключённые)", pairs: "список пар",
  disabled_pairs: "отключённые пары", pruned_blocked: "связки, отключённые кнопкой", risk_limit_pct: "лимит риска", default_risk_pct: "риск по умолчанию",
  limit_cancel_bars: "отмена лимитки", candle_source: "источник свечей", tv_exchange: "биржа TradingView", signal_source: "источник сигналов" };
const COL_RU = { improvements: "пакеты самоулучшения", bo_packages: "пакеты пробоев", stop_packages: "пакеты стопов", bo_config_history: "таймлайн настроек",
  bo_rollbacks: "журнал возвратов", prune_log: "история отключений", bo_rules_runs: "анализ правил", stop_runs: "подбор стопа", bo_entry_runs: "самоанализ входа",
  bo_thresholds: "сравнение порогов ATR", backtest_runs: "запуски бэктеста", self_analysis: "самоанализ" };
const btn = "flex items-center gap-2 h-9 px-3 text-xs rounded-sm border border-[#262626] hover:border-neutral-500 disabled:opacity-40";

export const Fingerprint = ({ fp, testId }) => (
  <div data-testid={testId} className="font-mono text-xs space-y-0.5">
    <div className="text-white">{fp.trades} сделок · {sg(fp.total_r)} · настройки #{fp.settings_hash}</div>
    <div className="text-neutral-400">{Object.entries(fp.strategies).map(([k, v]) => `${k} ${v.n}/${sg(v.total_r)}`).join(" · ")}</div>
    <div className="text-neutral-500">пробои: {fp.breakouts.events} событий · {fp.breakouts.closed} сделок · {sg(fp.breakouts.total_r)}</div>
  </div>
);

const Cmp = ({ label, a, b }) => (
  <tr className="border-t border-[#1a1a1a]">
    <td className="py-1 text-xs text-neutral-400">{label}</td><td className="font-mono text-xs">{a}</td>
    <td className={`font-mono text-xs ${String(a) !== String(b) ? "text-amber-300" : "text-neutral-500"}`}>{b}</td>
  </tr>
);

const Preview = ({ p }) => (
  <div className="space-y-3 text-neutral-300">
    <div className="text-xs text-neutral-500">Пакет выгружен {fmtDate(p.bundle_at)}</div>
    <table className="w-full" data-testid="sync-compare">
      <thead><tr className="text-[10px] uppercase tracking-wider text-neutral-500 text-left"><th className="font-medium" /><th className="font-medium">Сейчас</th><th className="font-medium">После загрузки</th></tr></thead>
      <tbody>
        <Cmp label="Сделки бэктеста и CSV" a={`${p.now.trades} · ${sg(p.now.total_r)}`} b={`${p.after.trades} · ${sg(p.after.total_r)}`} />
        {Object.keys(p.now.strategies).map((k) => <Cmp key={k} label={k} a={`${p.now.strategies[k].n} · ${sg(p.now.strategies[k].total_r)}`} b={`${p.after.strategies[k].n} · ${sg(p.after.strategies[k].total_r)}`} />)}
        <Cmp label="История пробоев" a={`${p.now.breakouts.events} · ${sg(p.now.breakouts.total_r)}`} b={`${p.after.breakouts.events} · ${sg(p.after.breakouts.total_r)}`} />
        <Cmp label="Настройки" a={`#${p.now.settings_hash}`} b={`#${p.after.settings_hash}`} />
        {Object.entries(p.collections).filter(([, v]) => v.now !== v.after).map(([k, v]) => <Cmp key={k} label={COL_RU[k] || k} a={v.now} b={v.after} />)}
      </tbody>
    </table>
    <div className="text-xs" data-testid="sync-settings-changed">Изменятся настройки: {p.settings_changed.length ? p.settings_changed.map((k) => SET_RU[k] || k).join(", ") : "без изменений"}</div>
    <div className="text-[11px] text-neutral-500">Не трогаются: форвард-сделки этой версии, демо, Telegram, аварийная пауза. Перед заменой сохраняется резервная копия.</div>
  </div>
);

export const DataSyncPanel = () => {
  const [st, setSt] = useState(null);
  const [pv, setPv] = useState(null);
  const [busy, setBusy] = useState(false);
  const [ask, setAsk] = useState("");
  const ref = useRef(null);
  const load = useCallback(() => api.get("/sync/status").then((r) => setSt(r.data)), []);
  useEffect(() => { load(); }, [load]);
  const pick = async (e) => {
    const f = e.target.files?.[0];
    e.target.value = "";
    if (!f) return;
    setBusy(true);
    try {
      const fd = new FormData();
      fd.append("file", f);
      const r = await api.post("/sync/preview", fd);
      setPv(r.data); setAsk("apply");
    } catch (er) { toast.error(errMsg(er)); } finally { setBusy(false); }
  };
  const run = async (path, msg) => {
    setBusy(true);
    try { const r = await api.post(path); setSt(r.data); toast.success(msg); } catch (er) { toast.error(errMsg(er)); } finally { setBusy(false); setPv(null); }
  };
  if (!st) return null;
  return (
    <Panel title="Перенос данных · предпросмотр → опубликованная версия" testId="sync-panel">
      <p className="text-sm text-neutral-400 mb-4 max-w-4xl">
        У опубликованной версии своя база: при публикации копируется только код. Поэтому бэктест, CSV, история пробоев, стопы, правила и отключения там другие, и статистика расходится.
        Выгрузите файл здесь (в предпросмотре) и загрузите его в Настройках опубликованной версии — отпечатки ниже должны совпасть. Форвард-сделки у каждой версии свои.
      </p>
      <div className="grid md:grid-cols-[1fr_auto] gap-6 items-start">
        <div>
          <div className="text-[11px] uppercase tracking-[0.12em] text-neutral-500 mb-1">Отпечаток этой версии</div>
          <Fingerprint fp={st.fingerprint} testId="sync-fingerprint" />
        </div>
        <div className="flex flex-wrap gap-2">
          <a data-testid="sync-export-button" href={`${BACKEND_URL}/api/sync/export`} download className={btn}><Download className="w-3.5 h-3.5" />Выгрузить данные</a>
          <button data-testid="sync-import-button" disabled={busy} onClick={() => ref.current?.click()} className={btn}><Upload className="w-3.5 h-3.5" />{busy ? "Обработка…" : "Загрузить данные"}</button>
          <input ref={ref} data-testid="sync-file-input" type="file" accept=".gz,.json,application/gzip" className="hidden" onChange={pick} />
          <button data-testid="sync-restore-button" disabled={!st.backup_at || busy} onClick={() => setAsk("restore")} className={`${btn} border-amber-500/50 text-amber-200`}>
            <Undo2 className="w-3.5 h-3.5" />Вернуть как было</button>
        </div>
      </div>
      {st.backup_at && <div data-testid="sync-backup-info" className="text-xs text-neutral-500 mt-3">Резервная копия от {fmtDate(st.backup_at)}</div>}
      <div className="text-[11px] text-neutral-600 mt-2">Если обе версии шлют сигналы в один Telegram и дубли не нужны — включите аварийную паузу в предпросмотре.</div>
      {st.log.length > 0 && <ol className="mt-3 space-y-0.5" data-testid="sync-log">{st.log.map((l, i) => (
        <li key={i} className="text-xs font-mono text-neutral-500">{fmtDate(l.at)} · {l.action === "import" ? "загружен пакет" : "возврат"} от {fmtDate(l.bundle_at)} · {l.fingerprint.trades} сд · {sg(l.fingerprint.total_r)}</li>
      ))}</ol>}
      <AlertDialog open={!!ask} onOpenChange={(o) => { if (!o) { setAsk(""); setPv(null); } }}>
        <AlertDialogContent className="bg-[#0a0a0a] border-[#262626] max-w-2xl" data-testid="sync-confirm-dialog">
          <AlertDialogHeader>
            <AlertDialogTitle>{ask === "restore" ? "Вернуть данные, какими они были до загрузки?" : "Заменить данные этой версии?"}</AlertDialogTitle>
            <AlertDialogDescription asChild>
              <div>{ask === "apply" && pv ? <Preview p={pv} /> : <span className="text-neutral-400">Восстановятся сделки бэктеста/CSV, история пробоев, пакеты и настройки из резервной копии от {fmtDate(st.backup_at)}.</span>}</div>
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel data-testid="sync-cancel">Отмена</AlertDialogCancel>
            <AlertDialogAction data-testid="sync-confirm" onClick={() => (ask === "restore" ? run("/sync/restore", "Данные возвращены") : run("/sync/apply", "Данные заменены — отпечаток обновлён"))}>
              {ask === "restore" ? "Вернуть" : "Заменить"}</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </Panel>
  );
};
