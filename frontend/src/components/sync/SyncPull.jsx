import { useState } from "react";
import { CloudDownload, PlugZap } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg } from "@/lib/api";
import { SectionList, fmtSize, toggleIn } from "@/components/sync/SectionList";
import { Fingerprint } from "@/components/sync/Fingerprint";

const inp = "h-9 bg-[#0e0e0e] border border-[#262626] px-2 font-mono text-xs text-white outline-none focus:border-[#3b82f6]";
const btn = "flex items-center gap-1.5 h-9 px-3 text-xs rounded-sm border disabled:opacity-40 transition-colors";
const ZERO = { added: 0, updated: 0, same: 0, skipped: 0 };

export const SyncPull = ({ onDone }) => {
  const [url, setUrl] = useState(localStorage.getItem("sync_url") || "");
  const [key, setKey] = useState("");
  const [man, setMan] = useState(null);
  const [sel, setSel] = useState([]);
  const [prog, setProg] = useState({});
  const [busy, setBusy] = useState(false);
  const check = async () => {
    setBusy(true); setProg({});
    try {
      const r = await api.post("/sync/remote-check", { url: url.trim(), key: key.trim() });
      setMan(r.data); setSel(r.data.sections.filter((s) => s.n > 0).map((s) => s.key)); localStorage.setItem("sync_url", url.trim());
    } catch (e) { setMan(null); toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  const one = async (s) => {
    const pages = s.parts.reduce((a, p) => a + p.pages, 0);
    const acc = { ...ZERO };
    let done = 0;
    setProg((p) => ({ ...p, [s.key]: { state: "run", done, pages } }));
    for (const part of s.parts) {
      for (let i = 0; i < part.pages; i += 1) {
        const r = await api.post("/sync/pull", { url: url.trim(), key: key.trim(), col: part.col, page: i });
        Object.keys(acc).forEach((k) => { acc[k] += r.data[k] || 0; });
        done += 1;
        setProg((p) => ({ ...p, [s.key]: { state: "run", done, pages } }));
      }
    }
    setProg((p) => ({ ...p, [s.key]: { state: "done", ...acc } }));
    return acc;
  };
  const pull = async () => {
    setBusy(true);
    const totals = {};
    let cur = null;
    try {
      await api.post("/sync/pull/begin", { sections: sel });
      for (const s of man.sections.filter((x) => sel.includes(x.key))) { cur = s.key; totals[s.key] = await one(s); }
      const r = await api.post("/sync/pull/finish", { url: url.trim(), sections: sel, totals });
      onDone(r.data); toast.success("Данные загружены — ничего не удалено");
    } catch (e) {
      if (cur) setProg((p) => ({ ...p, [cur]: { state: "error", msg: errMsg(e) } }));
      toast.error(errMsg(e));
    } finally { setBusy(false); }
  };
  const items = (man?.sections || []).map((s) => ({ ...s, info: `${s.n} ${s.unit} · ${fmtSize(s.size)}` }));
  return (
    <div className="border border-[#262626] p-4 space-y-3" data-testid="sync-receiver">
      <div className="text-[11px] uppercase tracking-[0.12em] text-neutral-500">Забрать данные с другой установки</div>
      <div className="flex flex-wrap gap-2">
        <input data-testid="sync-remote-url" value={url} onChange={(e) => { setUrl(e.target.value); setMan(null); }} placeholder="https://адрес-источника" className={`${inp} flex-1 min-w-[220px]`} />
        <input data-testid="sync-remote-key" value={key} onChange={(e) => { setKey(e.target.value); setMan(null); }} placeholder="ключ" type="password" className={`${inp} w-44`} />
        <button data-testid="sync-remote-check" disabled={busy || !url || !key} onClick={check} className={`${btn} border-[#262626] hover:border-neutral-500`}><PlugZap className="w-3.5 h-3.5" />Проверить</button>
      </div>
      {man && (
        <div className="space-y-3" data-testid="sync-remote-manifest">
          <div className="grid sm:grid-cols-2 gap-3">
            <div><div className="text-[10px] uppercase tracking-wider text-neutral-500 mb-0.5">Источник</div><Fingerprint fp={man.fingerprint} testId="sync-remote-fp" /></div>
            <div><div className="text-[10px] uppercase tracking-wider text-neutral-500 mb-0.5">Эта установка</div><Fingerprint fp={man.local} testId="sync-local-fp" /></div>
          </div>
          <SectionList items={items} sel={sel} onToggle={toggleIn(setSel)} prog={prog} testPrefix="sync-pull" disabled={busy} />
          <button data-testid="sync-pull-button" disabled={busy || !sel.length} onClick={pull} className={`${btn} bg-[#3b82f6] border-[#3b82f6] hover:bg-blue-500 text-white`}>
            <CloudDownload className="w-3.5 h-3.5" />{busy ? "Загрузка…" : `Загрузить выбранное (${sel.length})`}</button>
          <p className="text-[11px] text-neutral-500">Новые записи добавятся, совпадающие обновятся, ничего не удаляется. Перед загрузкой сохраняется резервная копия выбранных разделов. Автоторговля на этой установке не включается и ордера не ставятся.</p>
        </div>
      )}
    </div>
  );
};
