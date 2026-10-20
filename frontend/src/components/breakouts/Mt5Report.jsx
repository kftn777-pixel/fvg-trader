import { useCallback, useEffect, useRef, useState } from "react";
import { Upload, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg } from "@/lib/api";
import { Panel, Metric, RValue } from "@/components/Primitives";

const dt = (t) => (t ? new Date(t * 1000).toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", year: "2-digit", hour: "2-digit", minute: "2-digit", timeZone: "UTC" }) : "—");
const fp = (p) => (p == null ? "—" : Number(Number(p).toPrecision(6)));
const MATCH = { both: ["Совпала", "text-emerald-300"], mt5_only: ["Только MT5", "text-amber-300"], app_only: ["Только приложение", "text-blue-300"] };
const APP_GROUP = { open: ["Открыта в приложении", "text-sky-300"], pending: ["Лимитка в приложении", "text-neutral-400"], cancelled: ["Отменена (не исполнилась)", "text-neutral-500"] };
const day = (t) => (t ? new Date(t * 1000).toLocaleDateString("ru-RU", { day: "2-digit", month: "2-digit", year: "2-digit", timeZone: "UTC" }) : "—");
const label = (r) => (r.match === "app_only" && APP_GROUP[r.app.group]) || MATCH[r.match];

const Groups = ({ c }) => {
  const g = c.groups || {};
  const notClosed = (g.open || 0) + (g.pending || 0);
  return (
    <div className="space-y-1 text-xs" data-testid="mt5-groups">
      <div className="text-neutral-300" data-testid="mt5-closed-line">
        Закрытые за период {day(c.period?.[0])} – {day(c.period?.[1])}{c.period_from === "trades" ? " (по сделкам отчёта)" : ""}:
        <span className="font-mono text-white"> MT5 {c.closed?.mt5 ?? c.mt5.n} · приложение {c.closed?.app ?? c.app.n} · совпало {c.closed?.matched ?? c.matched}</span>
      </div>
      {notClosed > 0 && <div className="text-sky-300" data-testid="mt5-open-line">Открытые {g.open || 0} и ожидающие (лимитки) {g.pending || 0} — ещё не закрыты, в отчёте MT5 их нет. В сравнение количества и R они не входят.</div>}
      {g.cancelled > 0 && <div className="text-neutral-500" data-testid="mt5-cancelled-line">Отменённые {g.cancelled} — лимитка не исполнилась, сделки не было.</div>}
      {c.outside && c.outside.before + c.outside.after > 0 && (
        <div className="text-neutral-500" data-testid="mt5-outside-line">Вне периода отчёта: {c.outside.before} раньше и {c.outside.after} позже — в сравнение не попали.</div>
      )}
    </div>
  );
};

const Compare = ({ c }) => (
  <div className="space-y-4" data-testid="mt5-compare">
    <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-3">
      <Metric testId="mt5-matched" label="Совпало сделок" value={`${c.matched}`} sub={`${c.match_rate}% сделок MT5`} />
      <Metric testId="mt5-same" label="Тот же исход" value={c.same_outcome} sub="плюс/минус совпал" />
      <Metric testId="mt5-only" label="Только в MT5" value={c.mt5_only} />
      <Metric testId="app-only" label="Только в приложении" value={c.app_only} sub="закрытые" />
      <Metric testId="mt5-total" label="MT5 итог" value={`${c.mt5.total_r}R`} sub={`${c.mt5.n} закрытых · PF ${c.mt5.pf}`} />
      <Metric testId="app-total" label="Приложение итог" value={`${c.app.total_r}R`} sub={`${c.app.n} закрытых · PF ${c.app.pf}`} />
    </div>
    <Groups c={c} />
    <div className="overflow-x-auto scroll-thin max-h-[420px]">
      <table className="w-full text-sm">
        <thead className="sticky top-0 bg-[#0f0f0f]"><tr className="text-[11px] uppercase tracking-wider text-neutral-500 text-left">
          <th className="py-1 font-normal">Статус</th><th className="font-normal">Вход MT5</th><th className="font-normal">Сторона</th><th className="font-normal text-right">Вход MT5 / прил.</th>
          <th className="font-normal text-right">Стоп MT5 / прил.</th><th className="font-normal text-right">R MT5</th><th className="font-normal text-right">R прил.</th><th className="font-normal text-right">Сдвиг, ч</th>
        </tr></thead>
        <tbody>{c.rows.map((r, i) => {
          const [l, cl] = label(r);
          return (
            <tr key={i} data-testid={`mt5-row-${i}`} className="border-t border-[#1a1a1a]">
              <td className={`py-1.5 text-xs ${cl}`}>{l}</td>
              <td className="font-mono text-xs">{dt(r.mt5?.entry_time ?? (r.app && r.app.entry_t + 14400))}</td>
              <td className="text-xs">{(r.mt5?.direction || r.app?.direction || "").toUpperCase() || "—"}</td>
              <td className="text-right font-mono text-xs">{fp(r.mt5?.entry)} / {fp(r.app?.entry)}</td>
              <td className="text-right font-mono text-xs">{fp(r.mt5?.sl)} / {fp(r.app?.sl)}</td>
              <td className="text-right text-xs"><RValue r={r.mt5?.r} /></td>
              <td className="text-right text-xs"><RValue r={r.app?.r} /></td>
              <td className="text-right font-mono text-xs text-neutral-500">{r.offset_h ?? "—"}</td>
            </tr>
          );
        })}</tbody>
      </table>
    </div>
    <p className="text-[11px] text-neutral-600">Сделки сопоставляются по инструменту, стороне и времени входа (±10 ч — учитывает часовой пояс сервера брокера; «Сдвиг» показывает его). Время входа в приложении = открытие свечи H4 после подтверждения FVG. R в MT5 считается от стопа ордера. В отчёте MT5 только закрытые сделки, поэтому количество и итог сравниваются только по закрытым сделкам приложения за тот же период; открытые, лимитки и отменённые показаны отдельно.</p>
  </div>
);

export const Mt5Report = ({ symbols }) => {
  const [list, setList] = useState([]);
  const [sel, setSel] = useState(null);
  const [cmp, setCmp] = useState(null);
  const [sym, setSym] = useState("");
  const [busy, setBusy] = useState(false);
  const inp = useRef(null);
  const load = useCallback(() => api.get("/mt5/reports").then((r) => { setList(r.data); setSel((s) => s || r.data[0]?.id || null); }), []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { setCmp(null); if (sel) api.get(`/mt5/reports/${sel}/compare`).then((r) => setCmp(r.data)).catch((e) => toast.error(errMsg(e))); }, [sel]);
  const upload = async (f) => {
    if (!f) return;
    setBusy(true);
    const fd = new FormData();
    fd.append("file", f);
    if (sym) fd.append("app_symbol", sym);
    try {
      const r = await api.post("/mt5/reports", fd);
      toast.success(`Загружено сделок: ${r.data.trades}${r.data.app_symbol ? "" : " — выберите инструмент приложения"}`);
      await load(); setSel(r.data.id);
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); if (inp.current) inp.current.value = ""; }
  };
  const remap = async (v) => {
    try { await api.patch(`/mt5/reports/${sel}`, null, { params: { app_symbol: v } }); await load(); const r = await api.get(`/mt5/reports/${sel}/compare`); setCmp(r.data); } catch (e) { toast.error(errMsg(e)); }
  };
  const del = async () => {
    try { await api.delete(`/mt5/reports/${sel}`); setSel(null); setCmp(null); load(); } catch (e) { toast.error(errMsg(e)); }
  };
  const cur = list.find((x) => x.id === sel);
  const s = "h-8 bg-[#0a0a0a] border border-[#262626] px-2 text-xs";
  return (
    <Panel title="Отчёт тестера MT5 · сравнение с приложением" testId="mt5-report">
      <div className="flex flex-wrap items-center gap-2 mb-4">
        <select data-testid="mt5-upload-symbol" value={sym} onChange={(e) => setSym(e.target.value)} className={s}>
          <option value="">Инструмент: определить по отчёту</option>{symbols.map((x) => <option key={x.symbol} value={x.symbol}>{x.name}</option>)}
        </select>
        <input ref={inp} type="file" accept=".htm,.html" className="hidden" data-testid="mt5-file-input" onChange={(e) => upload(e.target.files?.[0])} />
        <button data-testid="mt5-upload-button" disabled={busy} onClick={() => inp.current?.click()} className="flex items-center gap-1.5 h-8 px-3 text-xs rounded-sm bg-[#3b82f6] hover:bg-blue-500 text-white disabled:opacity-50">
          <Upload className="w-3.5 h-3.5" />{busy ? "Загрузка…" : "Загрузить отчёт (.htm)"}
        </button>
        {list.length > 0 && (
          <select data-testid="mt5-report-select" value={sel || ""} onChange={(e) => setSel(e.target.value)} className={`${s} ml-auto`}>
            {list.map((r) => <option key={r.id} value={r.id}>{r.name} · {r.mt5_symbol} · {r.summary.n} сд. · {new Date(r.uploaded_at).toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" })}</option>)}
          </select>
        )}
        {cur && (
          <>
            <select data-testid="mt5-remap-symbol" value={cur.app_symbol || ""} onChange={(e) => remap(e.target.value)} className={s}>
              <option value="" disabled>Сравнить с…</option>{symbols.map((x) => <option key={x.symbol} value={x.symbol}>{x.name}</option>)}
            </select>
            <button data-testid="mt5-delete" onClick={del} className="h-8 px-2 border border-[#262626] text-neutral-400 hover:text-red-400"><Trash2 className="w-3.5 h-3.5" /></button>
          </>
        )}
      </div>
      {cmp ? <Compare c={cmp} /> : <div className="text-sm text-neutral-500">В тестере MT5: вкладка «Бэктест» → правый клик → «Отчёт» → «HTML (Internet Explorer)». Загрузите сохранённый .htm.</div>}
    </Panel>
  );
};
