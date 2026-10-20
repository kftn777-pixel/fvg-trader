import { useEffect, useRef, useState } from "react";
import { GitCompareArrows } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg, fmtDate } from "@/lib/api";
import { Panel, Metric } from "@/components/Primitives";

const OUT = { tp: "TP", sl: "SL", timeout: "по времени", gap: "гэп — без входа", closed: "закрыта" };
const SRC = { engine: "Движок", bo: "Пробой W" };
const sel = "h-8 bg-[#0a0a0a] border border-[#262626] px-2 font-mono text-xs";
const fr = (x, d = 2) => (x == null ? "—" : `${x > 0 ? "+" : ""}${Number(x).toFixed(d)}`);
const tone = (x) => (x == null ? "text-neutral-500" : x > 0 ? "text-emerald-400" : x < 0 ? "text-red-400" : "text-neutral-300");
const pct = (x) => (x == null ? "—" : `${x}%`);

const Summary = ({ s }) => (
  <div className="grid grid-cols-2 md:grid-cols-4 gap-3" data-testid="etf-summary">
    <Metric testId="etf-m-signals" label="Сигналов" value={s.n} sub={`сравнено ${s.compared} · вне сессии ETF ${s.out_session}`} />
    <Metric testId="etf-m-r" label="Сумма R: индекс → ETF" value={<span><span className={tone(s.r_index)}>{fr(s.r_index, 1)}</span> → <span className={tone(s.r_etf)}>{fr(s.r_etf, 1)}</span></span>}
      sub={`в среднем ${fr(s.delta_avg, 3)} R на сделку`} />
    <Metric testId="etf-m-win" label="Винрейт: индекс → ETF" value={`${pct(s.win_index)} → ${pct(s.win_etf)}`} sub={`итог сменился (плюс↔минус): ${s.flips}`} />
    <Metric testId="etf-m-missed" label="На ETF не было бы сделки" value={s.not_traded} sub={`R этих сделок на индексе: ${fr(s.missed_r, 1)}`} />
  </div>
);

const Groups = ({ g, testId }) => (
  <table className="w-full text-xs font-mono" data-testid={testId}>
    <thead><tr className="text-[10px] uppercase tracking-wider text-neutral-500 text-left">
      {["", "Сигналов", "Сравнено", "Вне сессии", "R индекса", "R ETF", "Δ R/сделку", "Винрейт инд.", "Винрейт ETF", "Без входа"].map((h) => <th key={h} className="pb-2 font-medium">{h}</th>)}
    </tr></thead>
    <tbody>{Object.entries(g).map(([k, s]) => (
      <tr key={k} className="border-t border-[#1a1a1a]" data-testid={`${testId}-${k}`}>
        <td className="py-1.5 text-neutral-200 font-sans">{SRC[k] || k}</td><td>{s.n}</td><td>{s.compared}</td><td>{s.out_session}</td>
        <td className={tone(s.r_index)}>{fr(s.r_index, 1)}</td><td className={tone(s.r_etf)}>{fr(s.r_etf, 1)}</td><td className={tone(s.delta_avg)}>{fr(s.delta_avg, 3)}</td>
        <td>{pct(s.win_index)}</td><td>{pct(s.win_etf)}</td><td>{s.not_traded}</td>
      </tr>
    ))}</tbody>
  </table>
);

const Rows = ({ rows }) => {
  const [etf, setEtf] = useState("all");
  const [src, setSrc] = useState("all");
  const [diff, setDiff] = useState(false);
  const shown = rows.filter((r) => (etf === "all" || r.etf === etf) && (src === "all" || r.src === src)
    && (!diff || r.r_etf == null || Math.abs(r.r_etf - r.r_index) > 0.05));
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-3 text-xs text-neutral-400">
        <select data-testid="etf-filter-etf" value={etf} onChange={(e) => setEtf(e.target.value)} className={sel}>
          {["all", "SPY", "QQQ", "DIA", "IWM"].map((x) => <option key={x} value={x}>{x === "all" ? "все ETF" : x}</option>)}</select>
        <select data-testid="etf-filter-src" value={src} onChange={(e) => setSrc(e.target.value)} className={sel}>
          <option value="all">все источники</option><option value="engine">движок</option><option value="bo">пробои W</option></select>
        <label className="flex items-center gap-2 cursor-pointer"><input data-testid="etf-filter-diff" type="checkbox" checked={diff} onChange={(e) => setDiff(e.target.checked)} />только расхождения</label>
        <span className="font-mono text-neutral-500" data-testid="etf-rows-count">{shown.length} из {rows.length}</span>
      </div>
      <div className="overflow-x-auto scroll-thin max-h-[28rem]">
        <table className="w-full text-xs" data-testid="etf-rows">
          <thead><tr className="text-[10px] uppercase tracking-wider text-neutral-500 text-left">
            {["Сигнал", "Источник", "Инструмент", "Сторона", "Тип", "Сессия ETF", "R индекса", "R ETF", "Δ R", "Итог на ETF", "Примечание"].map((h) => <th key={h} className="pb-2 font-medium">{h}</th>)}
          </tr></thead>
          <tbody>{shown.slice(0, 400).map((r) => {
            const d = r.r_etf == null ? null : r.r_etf - r.r_index;
            return (
              <tr key={`${r.src}-${r.ref}`} className="border-t border-[#1a1a1a]" data-testid={`etf-row-${r.src}-${r.ref}`}>
                <td className="py-1.5 font-mono">{fmtDate(r.t)}</td><td>{SRC[r.src]} · {r.kind}</td>
                <td className="font-mono">{r.base} → {r.etf}</td>
                <td className={r.direction === "long" ? "text-emerald-400" : "text-red-400"}>{r.direction.toUpperCase()}</td>
                <td>{r.type === "limit" ? "лимит" : "рынок"}</td>
                <td className={r.in_session ? "text-neutral-300" : "text-amber-300"}>{r.in_session == null ? "—" : r.in_session ? "в сессии" : "вне сессии"}</td>
                <td className={`font-mono ${tone(r.r_index)}`}>{fr(r.r_index)}</td><td className={`font-mono ${tone(r.r_etf)}`}>{fr(r.r_etf)}</td>
                <td className={`font-mono ${tone(d)}`}>{fr(d)}</td><td>{OUT[r.out_etf] || r.out_etf || "—"}</td>
                <td className="text-neutral-500">{r.note}</td>
              </tr>
            );
          })}</tbody>
        </table>
      </div>
    </div>
  );
};

export const EtfComparePanel = () => {
  const [d, setD] = useState(null);
  const timer = useRef(null);
  const load = () => api.get("/backtest/etf").then((r) => setD(r.data)).catch((e) => toast.error(errMsg(e)));
  useEffect(() => { load(); return () => clearInterval(timer.current); }, []);
  useEffect(() => {
    clearInterval(timer.current);
    if (d?.running) timer.current = setInterval(load, 3000);
  }, [d?.running]);
  const run = async () => {
    try { await api.post("/backtest/etf/run"); toast("Сравнение с ETF запущено"); setD((x) => ({ ...x, running: true })); } catch (e) { toast.error(errMsg(e)); }
  };
  const last = d?.last;
  return (
    <Panel title="Индексы через ETF · как замена на Bybit влияет на сигналы" testId="etf-panel"
      right={<button data-testid="etf-run" onClick={run} disabled={d?.running} className="flex items-center gap-1.5 h-8 px-3 text-xs bg-[#3b82f6] hover:bg-blue-500 text-white disabled:opacity-50">
        <GitCompareArrows className="w-3.5 h-3.5" />{d?.running ? "Идёт сравнение…" : last ? "Пересчитать" : "Сравнить"}</button>}>
      <div className="space-y-5">
        <p className="text-[11px] text-neutral-500 max-w-4xl">Исторические сигналы движка (бэктест и форвард) и пробоев W по US500, NAS100, US30, US2000 прогоняются на ценах SPY, QQQ, DIA, IWM:
          вход, SL и TP пересчитываются пропорционально цене на момент сигнала, сопровождение — по тем же правилам. Котировки ETF есть только в основную сессию США, поэтому сигнал вне её входит по открытию сессии,
          а если цена к открытию ушла за SL/TP — сделки нет. На Bybit SPYUSDT и др. торгуются 24/7, но вне сессии ликвидность ниже.</p>
        {last ? <>
          <div className="font-mono text-[11px] text-neutral-500" data-testid="etf-status">посчитано {fmtDate(last.at)}{Object.keys(last.errors || {}).length ? ` · ошибки: ${Object.keys(last.errors).join(", ")}` : ""}</div>
          <Summary s={last.summary.total} />
          <Groups g={last.summary.etf} testId="etf-by-etf" />
          <Groups g={{ ...last.summary.src, ...last.summary.session }} testId="etf-by-src" />
          <Rows rows={last.rows} />
        </> : <div className="text-sm text-neutral-500" data-testid="etf-empty">{d?.running ? "Загружаю котировки ETF и прогоняю сигналы…" : "Ещё не считалось — нажмите «Сравнить»."}</div>}
      </div>
    </Panel>
  );
};
