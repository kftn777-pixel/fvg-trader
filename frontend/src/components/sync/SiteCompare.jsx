import { useEffect, useState } from "react";
import { toast } from "sonner";
import { GitCompare, CloudDownload } from "lucide-react";
import { api, errMsg, fmtDate } from "@/lib/api";
import { Switch } from "@/components/ui/switch";
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from "@/components/ui/alert-dialog";

const inp = "h-9 bg-[#0e0e0e] border border-[#262626] px-2 font-mono text-xs text-white outline-none focus:border-[#3b82f6]";
const btn = "flex items-center gap-1.5 h-9 px-3 text-xs rounded-sm border disabled:opacity-40 transition-colors duration-150";
const v = (x) => (x == null || x === "" ? "—" : String(x));

const Chips = ({ items, tone }) => items?.length ? <div className={`text-[10px] font-mono ${tone} mt-0.5 break-words`}>{items.join(", ")}</div> : null;

export const Table = ({ rows, testId, cols = ["Параметр", "Превью (здесь)", "Сайт"] }) => (
  <table className="w-full text-xs" data-testid={testId}>
    <thead><tr className="text-left text-[10px] uppercase tracking-[0.12em] text-neutral-500 border-b border-[#262626]">{cols.map((c) => <th key={c} className="py-2 px-2 font-medium">{c}</th>)}</tr></thead>
    <tbody>{rows.map((r, i) => (
      <tr key={`${r.group || ""}${r.key || r.label}`} data-testid={`${testId}-row-${i}`} className={`border-b border-[#1a1a1a] align-top ${r.diff ? "bg-amber-500/[0.06]" : ""}`}>
        <td className="py-1.5 px-2 text-neutral-300">{r.group && <span className="text-neutral-600">{r.group} · </span>}{r.label}</td>
        <td className={`py-1.5 px-2 font-mono ${r.diff ? "text-sky-300" : "text-neutral-400"}`}>{v(r.here)}{r.only_here && <Chips items={r.only_here.length ? ["только здесь:", ...r.only_here] : []} tone="text-sky-400/80" />}</td>
        <td className={`py-1.5 px-2 font-mono ${r.diff ? "text-amber-200" : "text-neutral-400"}`}>{v(r.site)}{r.only_site && <Chips items={r.only_site.length ? ["только на сайте:", ...r.only_site] : []} tone="text-amber-300/80" />}</td>
      </tr>
    ))}</tbody>
  </table>
);

export const SiteCompare = ({ onDone }) => {
  const [url, setUrl] = useState("");
  const [key, setKey] = useState("");
  const [hasKey, setHasKey] = useState(false);
  const [d, setD] = useState(null);
  const [only, setOnly] = useState(true);
  const [busy, setBusy] = useState(null);
  const [ask, setAsk] = useState(false);
  useEffect(() => {
    api.get("/sync/site").then((r) => { setUrl(r.data.url || (window.location.hostname.endsWith("quantumtrade.app") ? "" : "https://quantumtrade.app")); setHasKey(r.data.has_key); });
  }, []);
  const run = async (kind) => {
    setBusy(kind);
    try {
      const r = (await api.post(`/sync/site/${kind}`, { url: url.trim() || null, key: key.trim() || null })).data;
      setD(r); setHasKey(true); setKey("");
      if (kind === "copy") { toast.success("Настройки сайта скопированы в превью — резервная копия сохранена"); onDone?.(); }
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(null); }
  };
  const rows = d ? (only ? d.rows.filter((r) => r.diff) : d.rows) : [];
  return (
    <div className="border border-[#262626] p-4 space-y-3" data-testid="site-compare">
      <div className="text-[11px] uppercase tracking-[0.12em] text-neutral-500">Превью ↔ сайт: сравнение и копирование настроек</div>
      <div className="flex flex-wrap gap-2">
        <input data-testid="site-url" value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://quantumtrade.app" className={`${inp} flex-1 min-w-[220px]`} />
        <input data-testid="site-key" value={key} onChange={(e) => setKey(e.target.value)} placeholder={hasKey ? "ключ сохранён" : "ключ сайта"} type="password" className={`${inp} w-44`} />
        <button data-testid="site-compare-btn" disabled={!!busy || !url || (!key && !hasKey)} onClick={() => run("compare")} className={`${btn} border-[#262626] hover:border-neutral-500`}>
          <GitCompare className="w-3.5 h-3.5" />{busy === "compare" ? "Сравниваю…" : "Сравнить с сайтом"}</button>
        <button data-testid="site-copy-btn" disabled={!!busy || !url || (!key && !hasKey)} onClick={() => setAsk(true)} className={`${btn} bg-[#3b82f6] border-[#3b82f6] hover:bg-blue-500 text-white`}>
          <CloudDownload className="w-3.5 h-3.5" />{busy === "copy" ? "Копирую…" : "Скопировать настройки с сайта"}</button>
      </div>
      <p className="text-[11px] text-neutral-500">Ключ создаётся на сайте: Настройки → Синхронизация → «Создать ключ». Здесь он запоминается — дальше сравнение и копирование в один клик.</p>
      {d && (
        <div className="space-y-4" data-testid="site-compare-result">
          <div className="flex flex-wrap items-center gap-4 text-xs">
            <span data-testid="site-diff-count" className={d.n_diff ? "text-amber-300" : "text-emerald-300"}>{d.n_diff ? `Различий в настройках: ${d.n_diff}` : "Настройки совпадают"}</span>
            <span className="text-neutral-500">сравнено {fmtDate(d.at)}{d.totals ? " · после копирования" : ""}</span>
            <label className="flex items-center gap-2 text-neutral-400 ml-auto"><Switch data-testid="site-only-diff" checked={only} onCheckedChange={setOnly} />только различия</label>
          </div>
          {rows.length > 0 && <div className="max-h-[420px] overflow-y-auto scroll-thin"><Table rows={rows} testId="site-settings-table" /></div>}
          <div>
            <div className="text-[11px] uppercase tracking-[0.12em] text-neutral-500 mb-1">Бэктест</div>
            <Table rows={d.bt} testId="site-bt-table" cols={["Показатель", "Превью (здесь)", "Сайт"]} />
            <p className="text-[11px] text-neutral-600 mt-1">Сделки бэктеста не копируются этой кнопкой — после копирования настроек перезапустите бэктест в превью, либо перенесите раздел «Сделки бэктеста» ниже.</p>
          </div>
        </div>
      )}
      <AlertDialog open={ask} onOpenChange={setAsk}>
        <AlertDialogContent className="bg-[#0a0a0a] border-[#262626]" data-testid="site-copy-dialog">
          <AlertDialogHeader>
            <AlertDialogTitle>Скопировать настройки с сайта в превью?</AlertDialogTitle>
            <AlertDialogDescription>Настройки, параметры движка, автоторговли и фото-фильтра в превью заменятся настройками сайта. Перед этим сохраняется резервная копия — её можно вернуть кнопкой «Вернуть как было». Автоторговля в превью не включится, ключи и подключения останутся прежними.</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel data-testid="site-copy-cancel">Отмена</AlertDialogCancel>
            <AlertDialogAction data-testid="site-copy-confirm" onClick={() => run("copy")} className="bg-[#3b82f6] hover:bg-blue-500">Скопировать</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
};
