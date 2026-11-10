import { useCallback, useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { ArrowRight, GitCompare, Copy, Loader2 } from "lucide-react";
import { api, errMsg, fmtDate } from "@/lib/api";
import { Switch } from "@/components/ui/switch";
import { Table } from "@/components/sync/SiteCompare";
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from "@/components/ui/alert-dialog";

const inp = "h-9 bg-[#0e0e0e] border border-[#262626] px-2 font-mono text-xs text-white outline-none focus:border-[#3b82f6] transition-colors duration-150";
const btn = "flex items-center gap-1.5 h-9 px-3 text-xs rounded-sm border disabled:opacity-40 transition-colors duration-150";
const IS_PREVIEW = window.location.hostname.includes("preview.emergentagent.com");
const HERE = IS_PREVIEW ? "Превью" : "Сайт";
const THERE = IS_PREVIEW ? "Сайт" : "Превью";
const FROM = { pull: IS_PREVIEW ? "С сайта" : "Из превью", push: IS_PREVIEW ? "Из превью" : "С сайта" };

const Direction = ({ dir, setDir }) => (
  <div className="flex border border-[#262626] w-fit" data-testid="psync-direction">
    {[["pull", THERE, HERE], ["push", HERE, THERE]].map(([k, a, b]) => (
      <button key={k} data-testid={`psync-dir-${k}`} onClick={() => setDir(k)}
        className={`px-4 h-9 text-sm flex items-center gap-2 transition-colors duration-150 ${dir === k ? "bg-[#3b82f6] text-white" : "text-neutral-400 hover:text-white"}`}>
        {a}<ArrowRight className="w-3.5 h-3.5" />{b}
      </button>
    ))}
  </div>
);

const useJob = (onDone) => {
  const [job, setJob] = useState(null);
  const timer = useRef(null);
  const poll = useCallback((dir) => {
    clearInterval(timer.current);
    timer.current = setInterval(async () => {
      try {
        const s = (await api.get("/presets/sync/status", { params: { direction: dir } })).data;
        setJob(s);
        if (s.running) return;
        clearInterval(timer.current);
        if (s.error) toast.error(`Синхронизация не выполнена: ${s.error}`);
        else if (s.result) { toast.success(`Готово: сохранены наборы «${s.result.before}» и «${s.result.after}»${dir === "push" ? ` на стороне «${THERE}»` : ""}`); onDone?.(); }
      } catch (e) { clearInterval(timer.current); toast.error(errMsg(e)); setJob(null); }
    }, 3000);
  }, [onDone]);
  useEffect(() => () => clearInterval(timer.current), []);
  return [job, setJob, poll];
};

/** «Наборы»: preview ↔ site — differences first, then a copy in the chosen direction; the receiver keeps «До синхронизации» and saves the result as a set. */
export const PresetSync = ({ onDone }) => {
  const [url, setUrl] = useState("");
  const [key, setKey] = useState("");
  const [hasKey, setHasKey] = useState(false);
  const [dir, setDir] = useState("pull");
  const [extra, setExtra] = useState(false);
  const [d, setD] = useState(null);
  const [busy, setBusy] = useState(false);
  const [ask, setAsk] = useState(false);
  const [job, setJob, poll] = useJob(onDone);
  useEffect(() => {
    api.get("/sync/site").then((r) => { setUrl(r.data.url || (IS_PREVIEW ? "https://quantumtrade.app" : "")); setHasKey(r.data.has_key); }).catch(() => {});
  }, []);
  const src = () => ({ url: url.trim() || null, key: key.trim() || null });
  const compare = async () => {
    setBusy(true);
    try { setD((await api.post("/presets/sync/compare", src())).data); setHasKey(true); setKey(""); } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  const copy = async () => {
    setBusy(true);
    try {
      setJob((await api.post("/presets/sync/run", { ...src(), direction: dir, extra, label: FROM[dir], self_url: window.location.origin })).data);
      poll(dir);
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  const rows = d ? d.rows.filter((r) => r.diff) : [];
  const running = job?.running;
  const ready = url && (key || hasKey);
  const [to, from] = dir === "pull" ? [HERE, THERE] : [THERE, HERE];
  return (
    <div className="space-y-4" data-testid="preset-sync">
      <Direction dir={dir} setDir={(k) => { setDir(k); }} />
      <div className="flex flex-wrap gap-2">
        <input data-testid="psync-url" value={url} onChange={(e) => setUrl(e.target.value)} placeholder={`адрес: ${THERE.toLowerCase()}`} className={`${inp} flex-1 min-w-[240px]`} />
        <input data-testid="psync-key" value={key} onChange={(e) => setKey(e.target.value)} placeholder={hasKey ? "ключ сохранён" : `ключ: ${THERE.toLowerCase()}`} type="password" className={`${inp} w-44`} />
        <button data-testid="psync-compare-btn" disabled={busy || running || !ready} onClick={compare} className={`${btn} border-[#262626] text-neutral-300 hover:border-neutral-500`}>
          {busy && !ask ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <GitCompare className="w-3.5 h-3.5" />}Показать различия</button>
        <button data-testid="psync-copy-btn" disabled={busy || running || !d} onClick={() => setAsk(true)} className={`${btn} bg-[#3b82f6] border-[#3b82f6] hover:bg-blue-500 text-white`}>
          {running ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Copy className="w-3.5 h-3.5" />}Копировать {from} → {to}</button>
      </div>
      <label className="flex items-center gap-2 text-xs text-neutral-300 w-fit cursor-pointer">
        <Switch data-testid="psync-extra" checked={extra} onCheckedChange={setExtra} />Также результаты бэктеста, историю пробоев и пакеты правил (заменяются целиком)
      </label>
      <p className="text-[11px] text-neutral-500 leading-relaxed">Ключ создаётся на другой стороне: Настройки → Перенос данных → «Создать ключ». Копируются все настройки движка, пар, фильтров, сетки, автоторговли и фото-фильтра; ключи, токены, включение автоторговли и исполнитель остаются как были. Перед заменой принимающая сторона сохраняет свои настройки набором «До синхронизации», после — новым набором.</p>
      {running && <div data-testid="psync-stage" className="text-xs text-sky-300 font-mono flex items-center gap-2"><Loader2 className="w-3.5 h-3.5 animate-spin" />{job.stage || "идёт синхронизация…"}</div>}
      {d && (
        <div className="space-y-3" data-testid="psync-result">
          <div data-testid="psync-diff-count" className={`text-xs ${rows.length ? "text-amber-300" : "text-emerald-300"}`}>
            {rows.length ? `Различий в настройках: ${rows.length} — после копирования «${to}» станет как «${from}»` : "Настройки совпадают"} <span className="text-neutral-500">· {fmtDate(d.at)}</span></div>
          {rows.length > 0 && <div className="max-h-[380px] overflow-y-auto scroll-thin"><Table rows={rows} testId="psync-table" cols={["Параметр", HERE, THERE]} /></div>}
          {extra && <Table rows={d.bt} testId="psync-bt-table" cols={["Бэктест", HERE, THERE]} />}
        </div>
      )}
      <AlertDialog open={ask} onOpenChange={setAsk}>
        <AlertDialogContent className="bg-[#0a0a0a] border-[#262626]" data-testid="psync-dialog">
          <AlertDialogHeader>
            <AlertDialogTitle>Копировать настройки: {from} → {to}?</AlertDialogTitle>
            <AlertDialogDescription>Настройки «{to}» заменятся настройками «{from}» ({rows.length} различий){extra ? ", а также результаты бэктеста, история пробоев и пакеты правил" : ""}. Перед заменой сохранится набор «До синхронизации», после — набор «{FROM[dir]} …». Автоторговля, ключи и подключения не меняются.</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel data-testid="psync-cancel">Отмена</AlertDialogCancel>
            <AlertDialogAction data-testid="psync-confirm" onClick={copy} className="bg-[#3b82f6] hover:bg-blue-500">Копировать</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
};
