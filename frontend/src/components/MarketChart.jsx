import { useEffect, useRef, useState } from "react";
import { createChart, CrosshairMode, LineStyle } from "lightweight-charts";
import { api, errMsg, COLORS, PHASE_RU } from "@/lib/api";

const firstIdx = (candles, t) => {
  let lo = 0, hi = candles.length;
  while (lo < hi) { const m = (lo + hi) >> 1; if (candles[m].time < t) lo = m + 1; else hi = m; }
  return lo;
};

const prec = (sym) => (sym.endsWith("JPY") ? 3 : sym.startsWith("XAU") ? 2 : 5);

const useChartData = (symbol, tf) => {
  const [data, setData] = useState(null);
  const [err, setErr] = useState(null);
  useEffect(() => {
    setData(null); setErr(null);
    api.get(`/chart-data/${symbol}`, { params: { tf } }).then((r) => setData(r.data)).catch((e) => setErr(errMsg(e)));
  }, [symbol, tf]);
  return { data, err };
};

const drawLevels = (series, data, trade) => {
  const line = (price, color, title, style = LineStyle.Solid) =>
    price != null && series.createPriceLine({ price, color, title, lineWidth: 1, lineStyle: style, axisLabelVisible: true });
  line(data.frac_up, COLORS.frac, "W фрактал ↑", LineStyle.Dotted);
  line(data.frac_down, COLORS.frac, "W фрактал ↓", LineStyle.Dotted);
  const ll = data.last_low;
  if (ll && ll.price !== data.frac_down) line(ll.price, COLORS.frac, `Посл. W фрактал ↓${ll.swept ? " (снят)" : ""}`, LineStyle.Dashed);
  if (data.frac_down_ext) line(data.frac_down_ext.price, COLORS.frac, "Ближ. неснятый W фрактал ↓ (p2, >52 нед.)", LineStyle.Dotted);
  const lh = data.last_high;
  if (lh && lh.price !== data.frac_up) line(lh.price, COLORS.frac, `Посл. W фрактал ↑${lh.swept ? " (снят)" : ""}`, LineStyle.Dashed);
  if (trade) {
    line(trade.entry, "#ffffff", "Вход");
    line(trade.sl, "#ef4444", "Стоп");
    line(trade.tp, "#22c55e", "Тейк");
  }
  if (data.fractals?.length) {
    series.setMarkers(data.fractals.map((f) => ({
      time: f.t, position: f.kind === "high" ? "aboveBar" : "belowBar",
      color: f.swept ? "#a855f766" : COLORS.frac, shape: f.kind === "high" ? "arrowDown" : "arrowUp",
    })).sort((a, b) => a.time - b.time));
  }
};

const TFS = [["W", "W1"], ["D", "D1"], ["H4", "H4"]];

const Toolbar = ({ tf, setTf, showH4, setShowH4, testId, right }) => (
  <div className="absolute top-3 z-10 flex items-center gap-2" style={{ right: right + 8 }}>
    <div className="flex border border-[#262626] bg-[#111111]" data-testid={`${testId}-tf-switch`}>
      {TFS.map(([v, l]) => (
        <button key={v} data-testid={`${testId}-tf-${v}`} onClick={() => setTf(v)}
          className={`px-2.5 h-7 font-mono text-[11px] transition-colors duration-150 ${tf === v ? "bg-[#3b82f6] text-white" : "text-neutral-400 hover:text-white"}`}>{l}</button>
      ))}
    </div>
    <button data-testid={`${testId}-toggle-h4fvg`} onClick={() => setShowH4(!showH4)} disabled={tf !== "H4"}
      title={tf !== "H4" ? "H4 FVG доступны на таймфрейме H4" : ""}
      className={`flex items-center gap-1.5 px-2.5 h-7 font-mono text-[11px] border transition-colors duration-150 disabled:opacity-40 disabled:cursor-not-allowed ${showH4 && tf === "H4" ? "border-[#3b82f6] bg-[#3b82f6]/15 text-white" : "border-[#262626] bg-[#111111] text-neutral-500 hover:text-white"}`}>
      <span className="w-2.5 h-2.5" style={{ background: showH4 && tf === "H4" ? COLORS.h4 : "transparent", border: `1px solid ${COLORS.h4}` }} />
      H4 FVG {showH4 ? "вкл" : "выкл"}
    </button>
  </div>
);

export const MarketChart = ({ symbol, tf: initialTf = "H4", trade, height = 420, testId = "market-chart" }) => {
  const ref = useRef(null);
  const [tf, setTf] = useState(initialTf);
  const [showH4, setShowH4State] = useState(() => localStorage.getItem("fvg.showH4") !== "0");
  const setShowH4 = (v) => { localStorage.setItem("fvg.showH4", v ? "1" : "0"); setShowH4State(v); };
  const { data, err } = useChartData(symbol, tf);
  const [boxes, setBoxes] = useState([]);
  const [inset, setInset] = useState({ r: 60, b: 28 });

  useEffect(() => {
    if (!data || !ref.current) return undefined;
    let alive = true;
    const chart = createChart(ref.current, {
      autoSize: true,
      localization: { locale: "ru-RU" },
      layout: { background: { type: "solid", color: "#0a0a0a" }, textColor: "#a3a3a3", fontFamily: "JetBrains Mono" },
      grid: { vertLines: { visible: false }, horzLines: { visible: false } },
      rightPriceScale: { borderColor: "#262626" },
      timeScale: { borderColor: "#262626", timeVisible: tf !== "W" },
      crosshair: { mode: CrosshairMode.Normal },
    });
    const series = chart.addCandlestickSeries({
      upColor: "#22c55e", downColor: "#ef4444", wickUpColor: "#22c55e", wickDownColor: "#ef4444", borderVisible: false,
      priceFormat: { type: "price", precision: prec(data.symbol), minMove: 1 / 10 ** prec(data.symbol) },
    });
    series.setData(data.candles);
    if (data.candles.length < 150) chart.timeScale().fitContent();
    drawLevels(series, data, trade);
    const line = (pts, opts) => {
      const l = chart.addLineSeries({ priceLineVisible: false, crosshairMarkerVisible: false, lastValueVisible: true, ...opts });
      l.setData(pts);
    };
    if (data.cb) line(data.cb.points, { color: COLORS.cb, lineWidth: 3, title: "ЦБ" });
    if (data.bank) {
      line(data.bank.buy, { color: COLORS.bank, lineWidth: 3, lineStyle: LineStyle.Dashed, title: "Банки пок." });
      line(data.bank.sell, { color: COLORS.bank, lineWidth: 3, lineStyle: LineStyle.Dashed, title: "Банки прод." });
      line(data.bank.mid, { color: COLORS.bank, lineWidth: 1, title: "Банки ср." });
    }
    const zones = [
      ...data.fvg.w.map((z) => ({ ...z, color: COLORS.w, label: "W" })),
      ...data.fvg.d.map((z) => ({ ...z, color: COLORS.d, label: "D" })),
      ...data.fvg.h4.map((z) => ({ ...z, color: COLORS.h4, label: "H4" })),
    ];
    const recompute = () => {
      if (!alive || !ref.current) return;
      const ts = chart.timeScale();
      const ps = chart.priceScale("right").width();
      const plotW = ref.current.clientWidth - ps;
      setInset({ r: ps, b: ts.height() });
      setBoxes(zones.map((z, i) => {
        const y1 = series.priceToCoordinate(z.top);
        const y2 = series.priceToCoordinate(z.bottom);
        const x = ts.logicalToCoordinate(firstIdx(data.candles, z.t));
        if (y1 == null || y2 == null || x == null) return null;
        const left = Math.max(x, 0);
        return { key: i, left, top: Math.min(y1, y2), height: Math.max(Math.abs(y2 - y1), 1), width: Math.max(plotW - left, 0), color: z.color, label: z.label, partial: z.partial };
      }).filter(Boolean));
    };
    chart.timeScale().subscribeVisibleLogicalRangeChange(recompute);
    const ro = new ResizeObserver(() => requestAnimationFrame(recompute));
    ro.observe(ref.current);
    const timers = [50, 300, 1000].map((ms) => setTimeout(recompute, ms));
    return () => {
      alive = false;
      timers.forEach(clearTimeout);
      ro.disconnect();
      chart.timeScale().unsubscribeVisibleLogicalRangeChange(recompute);
      chart.remove();
    };
  }, [data, trade, tf]);

  return (
    <div data-testid={testId} className="relative bg-[#0a0a0a] border border-[#262626]" style={{ height }}>
      <div ref={ref} className="absolute inset-0" />
      <div className="pointer-events-none absolute left-0 top-0 overflow-hidden z-[5]" style={{ right: inset.r, bottom: inset.b }}>
        {boxes.filter((b) => showH4 || b.label !== "H4").map((b) => (
          <div key={b.key} style={{ left: b.left, top: b.top, width: b.width, height: b.height, background: `${b.color}26`, borderTop: `1px solid ${b.color}99`, borderBottom: `1px solid ${b.color}99` }} className="absolute">
            <span className="absolute right-1 top-0 font-mono text-[9px]" style={{ color: b.color }}>{b.label} FVG{b.partial ? " · ост." : ""}</span>
          </div>
        ))}
      </div>
      {data && (
        <div className="absolute left-3 top-3 z-10 flex flex-wrap items-center gap-2 pointer-events-none" style={{ right: inset.r + 290 }}>
          <span className="font-mono text-xs bg-[#111111] border border-[#262626] px-2 py-1">{data.symbol} · {TFS.find(([v]) => v === tf)[1]}</span>
          <span data-testid={`${testId}-phase`} className="font-mono text-xs bg-[#111111] border px-2 py-1" style={{ borderColor: COLORS.frac }}>
            Фаза: {PHASE_RU[data.phase.phase]}{data.phase.bias === "up" ? " ↑" : data.phase.bias === "down" ? " ↓" : ""}
          </span>
          <span data-testid={`${testId}-cb-legend`} className="font-mono text-[10px] bg-[#111111] border px-2 py-1" style={{ borderColor: COLORS.cb, color: data.cb ? "#93c5fd" : "#737373" }}>
            {data.cb ? `━ Курс ЦБ · ${data.cb.label}` : "Курс ЦБ: нет данных"}
          </span>
          <span data-testid={`${testId}-bank-legend`} className="font-mono text-[10px] bg-[#111111] border px-2 py-1" style={{ borderColor: COLORS.bank, color: data.bank ? COLORS.bank : "#737373" }}>
            {data.bank ? `┅ Банки пок./прод. · ─ ср. · ${data.bank.banks.join(", ")}` : "Банки: нет открытых источников"}
          </span>
          {data.frac_up == null && <span data-testid={`${testId}-no-frac-up`} className="font-mono text-[10px] bg-[#111111] border border-[#a855f7]/50 text-purple-300 px-2 py-1">W фрактал ↑: нет неснятых за 52 нед. — показан последний</span>}
          {data.frac_down == null && <span data-testid={`${testId}-no-frac-down`} className="font-mono text-[10px] bg-[#111111] border border-[#a855f7]/50 text-purple-300 px-2 py-1">W фрактал ↓: нет неснятых за 52 нед.{data.frac_down_ext ? ` — ближайший неснятый ${data.frac_down_ext.price} (старше 52 нед.)` : " — показан последний"}</span>}
          {data.source === "demo" && <span className="font-mono text-[10px] text-amber-300 border border-amber-500/40 bg-amber-500/10 px-2 py-1">DEMO DATA</span>}
          {data.source === "stale" && <span className="font-mono text-[10px] text-red-300 border border-red-500/40 px-2 py-1">кэш · источник свечей недоступен</span>}
        </div>
      )}
      <Toolbar tf={tf} setTf={setTf} showH4={showH4} setShowH4={setShowH4} testId={testId} right={inset.r} />
      {!data && !err && <div className="absolute inset-0 grid place-items-center font-mono text-xs text-neutral-500 animate-pulse">загрузка свечей…</div>}
      {err && <div data-testid={`${testId}-error`} className="absolute inset-0 grid place-items-center font-mono text-xs text-red-400">{err}</div>}
    </div>
  );
};
