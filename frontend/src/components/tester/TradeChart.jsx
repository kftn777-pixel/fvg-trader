import { useEffect, useRef, useState } from "react";
import { createChart, CrosshairMode } from "lightweight-charts";
import { api, fmtPrice } from "@/lib/api";
import { Panel, RValue } from "@/components/Primitives";

const UP = "#22c55e", DN = "#ef4444";
const OUTCOME_RU = { tp: "тейк", sl: "стоп", be: "безубыток", exit: "по условию", time: "по времени", open: "открыта" };
const markers = (trades) => trades.flatMap((t) => {
  const lg = t.direction === "long";
  return [
    { time: t.entry_t, position: lg ? "belowBar" : "aboveBar", color: lg ? UP : DN, shape: lg ? "arrowUp" : "arrowDown", text: lg ? "L" : "S" },
    { time: t.exit_t, position: lg ? "aboveBar" : "belowBar", color: t.r > 0 ? UP : t.r < 0 ? DN : "#a3a3a3", shape: "circle", text: `${t.r > 0 ? "+" : ""}${t.r.toFixed(1)}R` },
  ];
}).sort((a, b) => a.time - b.time);

const snap = (times, t) => {
  let lo = 0, hi = times.length - 1;
  while (lo < hi) { const m = (lo + hi + 1) >> 1; if (times[m] <= t) lo = m; else hi = m - 1; }
  return times[lo];
};

const Chart = ({ data }) => {
  const box = useRef(null);
  useEffect(() => {
    if (!box.current || !data?.candles?.length) return undefined;
    const ch = createChart(box.current, { height: 420, layout: { background: { color: "#0a0a0a" }, textColor: "#a3a3a3" }, crosshair: { mode: CrosshairMode.Normal },
      grid: { vertLines: { color: "#161616" }, horzLines: { color: "#161616" } }, timeScale: { timeVisible: true, borderColor: "#262626" }, rightPriceScale: { borderColor: "#262626" } });
    const s = ch.addCandlestickSeries({ upColor: UP, downColor: DN, borderVisible: false, wickUpColor: UP, wickDownColor: DN });
    const c = data.candles.map((b) => ({ time: b.t, open: b.o, high: b.h, low: b.l, close: b.c }));
    s.setData(c);
    const times = c.map((x) => x.time);
    s.setMarkers(markers(data.trades).filter((m) => m.time >= times[0]).map((m) => ({ ...m, time: snap(times, m.time) })));
    const last = data.trades[data.trades.length - 1];
    if (last) ch.timeScale().setVisibleRange({ from: snap(times, last.entry_t - 86400 * 40), to: times[times.length - 1] });
    const ro = new ResizeObserver(() => ch.applyOptions({ width: box.current.clientWidth }));
    ro.observe(box.current);
    return () => { ro.disconnect(); ch.remove(); };
  }, [data]);
  return <div ref={box} className="w-full" data-testid="tester-chart-canvas" />;
};

/** Candles of the tested period with every entry (arrow) and exit (circle with R). */
export const TradeChart = ({ rid, symbols }) => {
  const [sym, setSym] = useState(symbols[0]);
  const [data, setData] = useState(null);
  useEffect(() => { setSym(symbols[0]); }, [rid]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (sym) api.get(`/tester/runs/${rid}/chart`, { params: { symbol: sym } }).then((r) => setData(r.data)); }, [rid, sym]);
  if (!symbols.length) return null;
  const tr = data?.trades || [];
  return (
    <Panel title="График со сделками" testId="tester-chart" right={
      <select data-testid="tester-chart-symbol" value={sym} onChange={(e) => setSym(e.target.value)} className="h-8 bg-[#0a0a0a] border border-[#262626] px-2 text-sm">
        {symbols.map((s) => <option key={s}>{s}</option>)}</select>}>
      <Chart data={data} />
      {data?.cut && <div data-testid="tester-chart-cut" className="text-[11px] text-neutral-500 mt-2">На графике последние {data.candles.length} свечей — более ранние сделки есть в таблице ниже.</div>}
      <div className="mt-3 max-h-64 overflow-y-auto scroll-thin">
        <table className="w-full text-xs font-mono" data-testid="tester-trades">
          <thead><tr className="text-neutral-500 text-left"><th className="py-1">Вход</th><th>Сторона</th><th>Цена</th><th>Стоп</th><th>Тейк</th><th>Выход</th><th>Исход</th><th className="text-right">R</th></tr></thead>
          <tbody>{[...tr].reverse().slice(0, 150).map((t, i) => (
            <tr key={`${t.entry_t}${t.direction}`} data-testid={`tester-trade-${i}`} className="border-t border-[#1a1a1a]">
              <td className="py-1">{new Date(t.entry_t * 1000).toLocaleString("ru-RU", { dateStyle: "short", timeStyle: "short" })}</td>
              <td className={t.direction === "long" ? "text-emerald-400" : "text-red-400"}>{t.direction === "long" ? "лонг" : "шорт"}</td>
              <td>{fmtPrice(t.entry, sym)}</td><td>{fmtPrice(t.sl, sym)}</td><td>{fmtPrice(t.tp, sym)}</td><td>{fmtPrice(t.exit, sym)}</td>
              <td className="text-neutral-400">{OUTCOME_RU[t.outcome] || t.outcome}</td><td className="text-right"><RValue r={t.r} /></td>
            </tr>))}</tbody>
        </table>
      </div>
    </Panel>
  );
};
