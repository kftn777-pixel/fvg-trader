import { useCallback, useEffect, useState } from "react";
import { Download, RefreshCw } from "lucide-react";
import { api, fmtDate, BACKEND_URL } from "@/lib/api";
import { Panel } from "@/components/Primitives";
import { Mt5Symbols } from "@/components/settings/Mt5Symbols";
import { EaHints } from "@/components/settings/EaHints";

const utc = (off) => (off == null ? "—" : `UTC${off >= 0 ? "+" : "−"}${Math.abs(off / 3600)}`);
const bar = (t) => (t ? fmtDate(new Date(t * 1000).toISOString()) : "—");

const Status = ({ f }) => (
  <div data-testid="mt5-feed-status" className={`border p-4 ${f.online ? "border-emerald-500/50 bg-emerald-500/5" : "border-[#262626]"}`}>
    <div className="flex items-center justify-between gap-2">
      <div data-testid="mt5-feed-online" className={`font-display text-xl font-bold ${f.online ? "text-emerald-400" : "text-neutral-400"}`}>{f.online ? "терминал на связи" : "нет связи"}</div>
      <span data-testid="mt5-feed-symbols" className="font-mono text-[11px] border border-[#262626] px-2 py-0.5 text-neutral-300">символов брокера: {f.symbols}</span>
    </div>
    <div className="font-mono text-xs text-neutral-500 mt-2 space-y-0.5">
      <div data-testid="mt5-feed-broker">{f.company || "брокер —"}{f.server ? ` · ${f.server}` : ""}{f.account ? ` · счёт ${f.account}` : ""}</div>
      <div data-testid="mt5-feed-last-poll">последний опрос: {f.at ? fmtDate(f.at) : "ещё не было"} · время сервера {utc(f.off)}</div>
      <div>список символов: {f.symbols_at ? fmtDate(new Date(f.symbols_at * 1000).toISOString()) : "ещё не получен"}</div>
    </div>
    {f.at && f.ver < f.need_ver && <div data-testid="mt5-feed-outdated" className="text-xs text-amber-300 mt-2">Советник версии {f.ver} не умеет передавать свечи — скачайте и скомпилируйте v{f.latest}.</div>}
    {f.at && f.ver >= f.need_ver && f.ver < f.latest && <div data-testid="mt5-feed-update" className="text-xs text-sky-300 mt-2">Есть v{f.latest}: передаёт свопы и комиссию за лот для бэктеста — скачайте и скомпилируйте заново.</div>}
    {(f.feed_err || f.ea_error) && <div data-testid="mt5-feed-error" className="font-mono text-[11px] text-red-300 mt-2 break-all">последняя ошибка: {f.feed_err || f.ea_error}</div>}
    {f.candle_source !== "mt5" && <div data-testid="mt5-feed-not-source" className="text-xs text-neutral-500 mt-2">Свечи сейчас из другого источника — выберите «MetaTrader 5» в блоке «Свечи» выше.</div>}
  </div>
);

const Mapping = ({ rows }) => (
  <div className="overflow-x-auto scroll-thin max-h-80">
    <table className="w-full text-xs" data-testid="mt5-mapping-table">
      <thead><tr className="text-[10px] uppercase tracking-wider text-neutral-500 text-left">
        {["Инструмент", "У брокера", "Свечей H4", "Последняя H4", "Источник"].map((h) => <th key={h} className="pb-2 font-medium">{h}</th>)}
      </tr></thead>
      <tbody>{rows.map((r) => (
        <tr key={r.base} className="border-t border-[#1a1a1a]" data-testid={`mt5-map-${r.base}`}>
          <td className="py-1.5 font-mono">{r.name}{r.name !== r.base && <span className="text-neutral-600"> · {r.base}</span>}</td>
          <td className="font-mono">{r.broker || <span className="text-neutral-600">нет</span>}</td>
          <td className="font-mono">{r.bars || "—"}</td>
          <td className="font-mono text-neutral-400">{bar(r.last)}</td>
          <td>{r.broker && r.bars ? <span className="text-emerald-400">MT5</span>
            : r.broker ? <span className="text-sky-300" title={r.err || "советник пришлёт при первом запросе"}>ждёт историю{r.err ? ` · ${r.err}` : ""}</span>
            : <span className="text-sky-300">TradingView</span>}</td>
        </tr>
      ))}</tbody>
    </table>
  </div>
);

export const Mt5Feed = () => {
  const [f, setF] = useState(null);
  const load = useCallback(() => api.get("/mt5/feed").then((r) => setF(r.data)).catch(() => {}), []);
  useEffect(() => {
    load();
    const id = setInterval(load, 15000);
    window.addEventListener("fvg:refresh", load);
    return () => { clearInterval(id); window.removeEventListener("fvg:refresh", load); };
  }, [load]);
  if (!f) return null;
  const mapped = f.rows.filter((r) => r.broker).length;
  return (
    <Panel title="MetaTrader 5 · свечи и символы брокера" testId="settings-mt5-panel"
      right={<button data-testid="mt5-feed-refresh" onClick={load} className="text-neutral-500 hover:text-white"><RefreshCw className="w-3.5 h-3.5" /></button>}>
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="space-y-3">
          <Status f={f} />
          <a data-testid="mt5-download-ea" href={`${BACKEND_URL}/api/autotrade/ea.mq5?url=${encodeURIComponent(BACKEND_URL)}`}
            className="inline-flex items-center gap-2 h-9 px-3 text-sm border border-[#3b82f6]/60 text-sky-300 hover:border-sky-400 transition-colors"><Download className="w-4 h-4" />Скачать FVG_MT5_Bridge.mq5</a>
          <EaHints testId="mt5-hints" texts={[f.feed_err, f.ea_error, ...(f.series_errs || []).map((x) => x.err)]} />
          <p className="text-[11px] text-neutral-600 leading-relaxed">Один советник на любом брокере: передаёт список символов и свечи H4/D/W, а при исполнителе «MT5» ещё и ставит ордера. Разрешите WebRequest для <span className="text-sky-300">{BACKEND_URL}</span> и повесьте советник на любой график. Голубые свечи на графиках — подстановка из TradingView (символа нет у брокера или терминал был офлайн).</p>
        </div>
        <div className="lg:col-span-2">
          <div className="text-[11px] uppercase tracking-[0.15em] text-neutral-500 mb-2" data-testid="mt5-mapping-count">Инструменты приложения → символы брокера · {mapped}/{f.rows.length}</div>
          <Mapping rows={f.rows} />
        </div>
      </div>
      {f.symbols > 0 && <Mt5Symbols onChange={load} />}
    </Panel>
  );
};
