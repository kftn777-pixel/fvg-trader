import { useEffect, useRef, useState } from "react";
import { createChart, CrosshairMode, LineStyle } from "lightweight-charts";
import { toast } from "sonner";
import { api, errMsg, COLORS, PHASE_RU } from "@/lib/api";
import { PositionBoxes, hitBox } from "@/components/PositionBoxes";
import { TradeMenu, PositionSettings } from "@/components/TradeMenu";
import { PriceLabels, MarkLabels, placeMarks, markOffset } from "@/components/chart/PriceLabels";
import { ChartBox } from "@/components/ChartBox";

const firstIdx = (candles, t) => {
  let lo = 0, hi = candles.length;
  while (lo < hi) { const m = (lo + hi) >> 1; if (candles[m].time < t) lo = m + 1; else hi = m; }
  return lo;
};

const TV = { bg: "#dbdbdb", text: "#131722", border: "#D1D4DC", up: "#089981", down: "#F23645", flat: "#787B86" };
const STRATS = ["S1", "S2", "S3", "R-C", "R-A", "MAN"];
const CHIP = "font-mono bg-white/90 border px-2 py-1 text-[#131722]";

const tradeExit = (tr) => tr.exit_price ?? (tr.source === "backtest" ? tr.tp : null);
const rColor = (r) => (r > 0 ? TV.up : r < 0 ? TV.down : TV.flat);

const useTrades = (symbol, strategy, reload) => {
  const [trades, setTrades] = useState([]);
  useEffect(() => {
    api.get(`/chart-trades/${encodeURIComponent(symbol)}`, { params: strategy ? { strategy } : {} }).then((r) => setTrades(r.data)).catch(() => setTrades([]));
  }, [symbol, strategy, reload]);
  return trades;
};

const loadPos = () => { try { return { account: 10000, labels: true, ...JSON.parse(localStorage.getItem("fvg.pos") || "{}") }; } catch { return { account: 10000, labels: true }; } };

const tradeGeometry = (trades, candles) => {
  const n = candles.length;
  const idx = (iso) => {
    const t = Date.parse(iso) / 1000;
    return t < candles[0].time ? -1 : Math.max(firstIdx(candles, t + 1) - 1, 0);
  };
  return trades.map((tr) => ({ tr, ie: idx(tr.setup_time), ix: tr.closed_time ? idx(tr.closed_time) : n - 1 }))
    .filter((g) => g.ix >= 0 && !(g.ie === -1 && !g.tr.closed_time && g.tr.status === "closed"));
};

const tradeMarkers = (geo, candles) => geo.flatMap(({ tr, ie, ix }) => {
  const long = tr.direction === "long";
  const out = [];
  if (ie >= 0) out.push({ time: candles[ie].time, position: long ? "belowBar" : "aboveBar", color: long ? TV.up : TV.down, shape: long ? "arrowUp" : "arrowDown", text: `${tr.strategy} ${long ? "Long" : "Short"}` });
  if (tr.status === "closed" && tr.closed_time && tr.result_r != null) {
    out.push({ time: candles[ix].time, position: long ? "aboveBar" : "belowBar", color: rColor(tr.result_r), shape: "circle", text: `${tr.result_r > 0 ? "+" : ""}${Number(tr.result_r).toFixed(1)}R` });
  }
  return out;
});

// bars TradingView supplied while the source is MetaTrader 5 (symbol missing at the broker / terminal offline)
const tvBar = ({ tv, ...c }) => (tv ? { ...c, color: c.close >= c.open ? "#38bdf8" : "#1e40af", borderColor: "#1e3a8a", wickColor: "#1e3a8a" } : c);
const SRC_BADGE = { mt5: ["MT5 · свечи брокера", "text-emerald-800 border-emerald-600/60"], "mt5+tv": ["MT5 + голубые свечи TradingView (терминал офлайн)", "text-blue-800 border-blue-500/60"],
  tv: ["TradingView вместо MT5 — символа нет у брокера / история ещё не пришла", "text-blue-800 border-blue-500/60"] };

const prec = (sym) => (sym.endsWith("JPY") ? 3 : sym.startsWith("XAU") ? 2 : 5);

const useChartData = (symbol, tf) => {
  const [data, setData] = useState(null);
  const [err, setErr] = useState(null);
  useEffect(() => {
    setData(null); setErr(null);
    api.get(`/chart-data/${encodeURIComponent(symbol)}`, { params: { tf } })
      .then((r) => setData({ ...r.data, tvBars: r.data.candles.filter((c) => c.tv).length, candles: r.data.candles.map(tvBar) })).catch((e) => setErr(errMsg(e)));
  }, [symbol, tf]);
  return { data, err };
};

// names of the lines go to <PriceLabels> (spread apart), the axis keeps only the price
const drawLevels = (series, data, trade, extraMarkers = []) => {
  const out = [];
  const line = (price, color, text, style = LineStyle.Solid) => {
    if (price == null) return;
    series.createPriceLine({ price, color, title: "", lineWidth: 1, lineStyle: style, axisLabelVisible: true });
    out.push({ price, color, text });
  };
  line(data.frac_up, COLORS.frac, "W фрактал ↑", LineStyle.Dotted);
  line(data.frac_down, COLORS.frac, "W фрактал ↓", LineStyle.Dotted);
  const ll = data.last_low;
  if (ll && ll.price !== data.frac_down) line(ll.price, COLORS.frac, `Посл. W фрактал ↓${ll.swept ? " (снят)" : ""}`, LineStyle.Dashed);
  if (data.frac_down_ext) line(data.frac_down_ext.price, COLORS.frac, "Ближ. неснятый W фрактал ↓ (p2, >52 нед.)", LineStyle.Dotted);
  const lh = data.last_high;
  if (lh && lh.price !== data.frac_up) line(lh.price, COLORS.frac, `Посл. W фрактал ↑${lh.swept ? " (снят)" : ""}`, LineStyle.Dashed);
  if (trade) {
    line(trade.entry, TV.text, "Вход");
    line(trade.sl, TV.down, "Стоп");
    line(trade.tp, TV.up, "Тейк");
  }
  const fr = (data.fractals || []).map((f) => ({
    time: f.t, position: f.kind === "high" ? "aboveBar" : "belowBar",
    color: f.swept ? "#a855f766" : COLORS.frac, shape: f.kind === "high" ? "arrowDown" : "arrowUp",
  }));
  series.setMarkers([...fr, ...extraMarkers].sort((a, b) => a.time - b.time));
  return out;
};

const TFS = [["W", "W1"], ["D", "D1"], ["H4", "H4"]];

const DrawBtn = ({ dir, drawMode, setDrawMode, testId }) => (
  <button data-testid={`${testId}-draw-${dir}`} onClick={() => setDrawMode(drawMode === dir ? null : dir)} title={dir === "long" ? "Длинная позиция" : "Короткая позиция"}
    className={`px-2 h-7 font-mono text-[11px] border transition-colors duration-150 ${drawMode === dir ? "bg-[#131722] text-white border-[#131722]" : "border-[#D1D4DC] bg-white text-[#131722] hover:bg-[#F0F3FA]"}`}>
    {dir === "long" ? "+ Long" : "+ Short"}
  </button>
);

const Toolbar = ({ tf, setTf, showH4, setShowH4, showTrades, setShowTrades, strategy, setStrategy, nTrades, testId, right, drawMode, setDrawMode, tbRef }) => (
  <div ref={tbRef} className="absolute top-3 left-2 z-10 flex flex-wrap justify-end items-center gap-2 pointer-events-none [&>*]:pointer-events-auto" style={{ right: right + 8 }}>
    <DrawBtn dir="long" drawMode={drawMode} setDrawMode={setDrawMode} testId={testId} />
    <DrawBtn dir="short" drawMode={drawMode} setDrawMode={setDrawMode} testId={testId} />
    <button data-testid={`${testId}-toggle-trades`} onClick={() => setShowTrades(!showTrades)}
      className={`px-2.5 h-7 font-mono text-[11px] border transition-colors duration-150 ${showTrades ? "border-[#089981] bg-[#089981]/15 text-[#131722]" : "border-[#D1D4DC] bg-white text-[#787B86] hover:text-[#131722]"}`}>
      Сделки {showTrades ? "вкл" : "выкл"} · {nTrades}
    </button>
    <select data-testid={`${testId}-strategy-filter`} value={strategy} onChange={(e) => setStrategy(e.target.value)}
      className="h-7 px-1 font-mono text-[11px] border border-[#D1D4DC] bg-white text-[#131722] outline-none">
      <option value="">Все стратегии</option>
      {STRATS.map((s) => <option key={s} value={s}>{s}</option>)}
    </select>
    <div className="flex border border-[#D1D4DC] bg-white" data-testid={`${testId}-tf-switch`}>
      {TFS.map(([v, l]) => (
        <button key={v} data-testid={`${testId}-tf-${v}`} onClick={() => setTf(v)}
          className={`px-2.5 h-7 font-mono text-[11px] transition-colors duration-150 ${tf === v ? "bg-[#2962FF] text-white" : "text-[#787B86] hover:text-[#131722]"}`}>{l}</button>
      ))}
    </div>
    <button data-testid={`${testId}-toggle-h4fvg`} onClick={() => setShowH4(!showH4)} disabled={tf !== "H4"}
      title={tf !== "H4" ? "H4 FVG доступны на таймфрейме H4" : ""}
      className={`flex items-center gap-1.5 px-2.5 h-7 font-mono text-[11px] border transition-colors duration-150 disabled:opacity-40 disabled:cursor-not-allowed ${showH4 && tf === "H4" ? "border-[#3b82f6] bg-[#3b82f6]/15 text-[#131722]" : "border-[#D1D4DC] bg-white text-[#787B86] hover:text-[#131722]"}`}>
      <span className="w-2.5 h-2.5" style={{ background: showH4 && tf === "H4" ? COLORS.h4 : "transparent", border: `1px solid ${COLORS.h4}` }} />
      H4 FVG {showH4 ? "вкл" : "выкл"}
    </button>
  </div>
);

const MarketChartView = ({ symbol, tf, setTf, strategy, setStrategy, drawMode, setDrawMode, trade, height = 420, testId = "market-chart", onOpenTrade }) => {
  const ref = useRef(null);
  const [showH4, setShowH4State] = useState(() => localStorage.getItem("fvg.showH4") !== "0");
  const setShowH4 = (v) => { localStorage.setItem("fvg.showH4", v ? "1" : "0"); setShowH4State(v); };
  const { data, err } = useChartData(symbol, tf);
  const [showTrades, setShowTradesState] = useState(() => localStorage.getItem("fvg.showTrades") !== "0");
  const setShowTrades = (v) => { localStorage.setItem("fvg.showTrades", v ? "1" : "0"); setShowTradesState(v); };
  const [reload, setReload] = useState(0);
  const [hidden, setHidden] = useState([]);
  const [menu, setMenu] = useState(null);
  const [posOpen, setPosOpen] = useState(false);
  const [pos, setPosState] = useState(loadPos);
  const setPos = (v) => { localStorage.setItem("fvg.pos", JSON.stringify(v)); setPosState(v); };
  const allTrades = useTrades(symbol, strategy, reload);
  const seriesRef = useRef(null);
  const chartRef = useRef(null);
  const [drag, setDrag] = useState(null);
  const dragRef = useRef(null);
  dragRef.current = drag;
  const trades = allTrades.filter((t) => !hidden.includes(t.id));
  const [tradeBoxes, setTradeBoxes] = useState([]);
  const [boxes, setBoxes] = useState([]);
  const [inset, setInset] = useState({ r: 60, b: 28 });
  const [lineLabels, setLineLabels] = useState([]);
  const [marks, setMarks] = useState({ items: [], off: 22 });
  const [plot, setPlot] = useState({ w: 0, h: 0 });
  const tbRef = useRef(null);
  const [band, setBand] = useState(44);
  useEffect(() => {
    const tb = tbRef.current;
    if (!tb) return undefined;
    const ro = new ResizeObserver(() => setBand(tb.offsetTop + tb.offsetHeight + 4));
    ro.observe(tb);
    return () => ro.disconnect();
  }, []);

  useEffect(() => {
    if (!data || !ref.current) return undefined;
    let alive = true;
    const chart = createChart(ref.current, {
      autoSize: true,
      localization: { locale: "ru-RU" },
      layout: { background: { type: "solid", color: TV.bg }, textColor: TV.text, fontFamily: "JetBrains Mono" },
      grid: { vertLines: { visible: false }, horzLines: { visible: false } },
      rightPriceScale: { borderColor: TV.border },
      timeScale: { borderColor: TV.border, timeVisible: tf !== "W" },
      crosshair: { mode: CrosshairMode.Normal },
    });
    const series = chart.addCandlestickSeries({
      upColor: "#ffffff", downColor: "#000000", wickUpColor: "#000000", wickDownColor: "#000000",
      borderVisible: true, borderUpColor: "#000000", borderDownColor: "#000000",
      priceFormat: { type: "price", precision: prec(data.symbol), minMove: 1 / 10 ** prec(data.symbol) },
    });
    series.setData(data.candles);
    seriesRef.current = series;
    chartRef.current = chart;
    if (data.candles.length < 150) chart.timeScale().fitContent();
    const geo = showTrades ? tradeGeometry(trades, data.candles) : [];
    const tms = tradeMarkers(geo, data.candles);
    const levels = drawLevels(series, data, trade, tms.map(({ text, ...m }) => m));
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
      setPlot({ w: plotW, h: ref.current.clientHeight - ts.height() });
      const X = (i) => ts.logicalToCoordinate(Math.max(i, 0));
      const Y = (p) => (p == null ? null : series.priceToCoordinate(p));
      setLineLabels(levels.map((l) => ({ y: Y(l.price), text: l.text, color: l.color })));
      setMarks({ off: markOffset(ts.options().barSpacing), items: tms.map((m) => {
        const c = data.candles[firstIdx(data.candles, m.time)], x = ts.timeToCoordinate(m.time), above = m.position === "aboveBar";
        const y = c ? Y(above ? c.high : c.low) : null;
        return x == null || y == null || x < 0 || x > plotW ? null : { x, y, above, text: m.text, color: m.color };
      }).filter(Boolean) });
      setTradeBoxes(geo.map(({ tr, ie, ix }, k) => {
        const x1 = ie < 0 ? 0 : X(ie);
        const x2 = X(Math.max(ix, ie + 1));
        const ye = Y(tr.entry);
        if (x1 == null || x2 == null || ye == null) return null;
        const hasBox = tr.source !== "backtest" && tr.sl !== tr.entry;
        const ex = tr.status === "closed" ? tradeExit(tr) : null;
        return { key: k, tr, x1, x2, ye, ytp: hasBox ? Y(tr.tp) : null, ysl: hasBox ? Y(tr.sl) : null, yx: ex == null ? null : Y(ex), xe: ie < 0 ? null : X(ie), r: tr.result_r };
      }).filter(Boolean));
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
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, trade, tf, allTrades, hidden, showTrades]);

  const [hover, setHover] = useState(null);
  useEffect(() => {
    if (!drawMode) return undefined;
    const k = (e) => e.key === "Escape" && setDrawMode(null);
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [drawMode, setDrawMode]);
  const onDragStart = (e, b, kind) => {
    e.preventDefault();
    e.stopPropagation();
    setMenu(null);
    setDrag({ tr: b.tr, kind, top: ref.current.getBoundingClientRect().top, y: kind === "sl" ? b.ysl : b.ytp, price: b.tr[kind] });
  };
  const dragging = !!drag;
  useEffect(() => {
    if (!dragging) return undefined;
    const move = (e) => {
      const d = dragRef.current;
      const y = e.clientY - d.top;
      const p = seriesRef.current?.coordinateToPrice(y);
      if (p != null) setDrag({ ...d, y, price: p });
    };
    const up = async () => {
      const d = dragRef.current;
      setDrag(null);
      if (!d || d.price === d.tr[d.kind]) return;
      const price = Number(d.price.toFixed(prec(symbol)));
      try {
        await api.patch(`/trades/${d.tr.id}/levels`, { [d.kind]: price });
        toast.success(`${d.kind === "sl" ? "Стоп" : "Тейк"} перенесён на ${price}`);
      } catch (err) { toast.error(errMsg(err)); }
      setReload((r) => r + 1);
    };
    window.addEventListener("mousemove", move);
    window.addEventListener("mouseup", up, { once: true });
    return () => { window.removeEventListener("mousemove", move); window.removeEventListener("mouseup", up); };
  }, [dragging, symbol]);
  const [live, setLive] = useState(null);
  useEffect(() => {
    if (!data) return undefined;
    let stop = false;
    const tick = () => api.get(`/live-bar/${encodeURIComponent(data.symbol)}`, { params: { tf } }).then((r) => {
      const b = r.data.bar && tvBar(r.data.bar);
      if (stop || !b || !seriesRef.current || b.time < data.candles[data.candles.length - 1].time) return;
      try { seriesRef.current.update(b); setLive(b); } catch { /* chart disposed */ }
    }).catch(() => {});
    tick();
    const id = setInterval(tick, 20000);
    return () => { stop = true; clearInterval(id); };
  }, [data, tf]);
  const shownBoxes = drag ? tradeBoxes.map((b) => (b.tr.id === drag.tr.id
    ? { ...b, [drag.kind === "sl" ? "ysl" : "ytp"]: drag.y, tr: { ...b.tr, [drag.kind]: drag.price } } : b)) : tradeBoxes;
  const shownZones = boxes.filter((b) => showH4 || b.label !== "H4");
  const zoneLabels = shownZones.filter((b) => b.top + b.height > 0 && b.top < plot.h)
    .map((b) => ({ y: Math.max(b.top, 0) + 7, text: `${b.label} FVG${b.partial ? " · ост." : ""}`, color: b.color }));
  const onMouseMove = (e) => {
    const rect = e.currentTarget.getBoundingClientRect();
    const b = hitBox(tradeBoxes, e.clientX - rect.left, e.clientY - rect.top);
    const id = b ? b.tr.id : null;
    if (id !== hover) setHover(id);
  };
  const onDrawClick = async (e) => {
    if (!drawMode || !data || e.target.closest("button,select,[data-testid=trade-context-menu]")) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const price = seriesRef.current?.coordinateToPrice(e.clientY - rect.top);
    const logical = chartRef.current?.timeScale().coordinateToLogical(e.clientX - rect.left);
    if (price == null || logical == null) return;
    const c = data.candles;
    const idx = Math.max(0, Math.min(c.length - 1, Math.round(logical)));
    const win = c.slice(Math.max(0, idx - 13), idx + 1);
    const risk = (win.reduce((a, x) => a + x.high - x.low, 0) / win.length) * 1.5;
    const sign = drawMode === "long" ? 1 : -1;
    const p = prec(data.symbol);
    const r = (v) => Number(v.toFixed(p));
    try {
      await api.post("/trades/manual", { symbol: data.symbol, direction: drawMode, entry: r(price), sl: r(price - sign * risk), tp: r(price + sign * 2 * risk), bar_time: c[idx].time });
      toast.success("Ручная позиция сохранена в журнал — тяните стоп и тейк");
      setReload((x) => x + 1);
    } catch (err) { toast.error(errMsg(err)); }
    setDrawMode(null);
  };
  const onContextMenu = (e) => {
    const rect = e.currentTarget.getBoundingClientRect();
    const x = e.clientX - rect.left, y = e.clientY - rect.top;
    const b = hitBox(tradeBoxes, x, y);
    if (!b) return;
    e.preventDefault();
    setMenu({ x: Math.min(x, rect.width - 300), y: Math.min(y, rect.height - 330), tr: b.tr, symbol: data.symbol });
  };

  return (
    <div data-testid={testId} className="relative border border-[#D1D4DC]" style={{ height, background: TV.bg }} onContextMenu={onContextMenu} onMouseMove={onMouseMove} onClick={onDrawClick}>
      {drawMode && <div data-testid={`${testId}-draw-hint`} className="absolute z-20 left-1/2 -translate-x-1/2 bottom-10 bg-[#131722] text-white text-xs px-3 py-1.5 rounded pointer-events-none">Кликните по графику, чтобы поставить вход ({drawMode === "long" ? "Long" : "Short"}). Esc — отмена</div>}
      <div ref={ref} className={`absolute inset-0 ${drawMode ? "cursor-crosshair" : ""}`} />
      <div className="pointer-events-none absolute left-0 top-0 overflow-hidden z-[5]" style={{ right: inset.r, bottom: inset.b }}>
        {data && <PositionBoxes boxes={shownBoxes} onDragStart={onDragStart} symbol={data.symbol} account={pos.account} lastClose={data.candles[data.candles.length - 1].close} showLabels={pos.labels} focusId={drag?.tr.id || hover || trade?.id} />}
        <svg className="absolute inset-0 w-full h-full">
          {tradeBoxes.filter((b) => b.yx != null && b.xe != null).map((b) => (
            <line key={`tl${b.key}`} data-testid="trade-link-line" x1={b.xe} y1={b.ye} x2={b.x2} y2={b.yx} stroke={rColor(b.r)} strokeWidth="1.2" strokeDasharray="3 3" />
          ))}
        </svg>
        {shownZones.map((b) => (
          <div key={b.key} style={{ left: b.left, top: b.top, width: b.width, height: b.height, background: `${b.color}26`, borderTop: `1px solid ${b.color}99`, borderBottom: `1px solid ${b.color}99` }} className="absolute" />
        ))}
        {plot.w > 0 && <MarkLabels marks={placeMarks(marks.items, { off: marks.off, min: band, max: plot.h })} width={plot.w} height={plot.h} testId={`${testId}-marks`} />}
        {plot.w > 0 && <PriceLabels labels={[...lineLabels, ...zoneLabels]} width={plot.w} height={plot.h} top={band} testId={`${testId}-labels`} />}
      </div>
      {data && (
        <div className="absolute left-3 z-10 flex flex-wrap items-center gap-2 pointer-events-none" style={band > 52 ? { top: band, right: inset.r + 8 } : { top: 12, right: inset.r + 640 }}>
          <span className="font-mono text-xs bg-white/90 border border-[#D1D4DC] px-2 py-1 text-[#131722]">{data.symbol} · {TFS.find(([v]) => v === tf)[1]}</span>
          <span data-testid={`${testId}-phase`} className="font-mono text-xs bg-white/90 border px-2 py-1 text-[#131722]" style={{ borderColor: COLORS.frac }}>
            Фаза: {PHASE_RU[data.phase.phase]}{data.phase.bias === "up" ? " ↑" : data.phase.bias === "down" ? " ↓" : ""}
          </span>
          <span data-testid={`${testId}-cb-legend`} className="font-mono text-[10px] bg-white/90 border px-2 py-1" style={{ borderColor: COLORS.cb, color: data.cb ? COLORS.cb : TV.flat }}>
            {data.cb ? `━ Курс ЦБ · ${data.cb.label}` : "Курс ЦБ: нет данных"}
          </span>
          <span data-testid={`${testId}-bank-legend`} className="font-mono text-[10px] bg-white/90 border px-2 py-1" style={{ borderColor: COLORS.bank, color: data.bank ? COLORS.bank : TV.flat }}>
            {data.bank ? `┅ Банки пок./прод. · ─ ср. · ${data.bank.banks.join(", ")}` : "Банки: нет открытых источников"}
          </span>
          {data.frac_up == null && <span data-testid={`${testId}-no-frac-up`} className="font-mono text-[10px] bg-white/90 border border-[#a855f7]/50 text-purple-700 px-2 py-1">W фрактал ↑: нет неснятых за 52 нед. — показан последний</span>}
          {data.frac_down == null && <span data-testid={`${testId}-no-frac-down`} className="font-mono text-[10px] bg-white/90 border border-[#a855f7]/50 text-purple-700 px-2 py-1">W фрактал ↓: нет неснятых за 52 нед.{data.frac_down_ext ? ` — ближайший неснятый ${data.frac_down_ext.price} (старше 52 нед.)` : " — показан последний"}</span>}
          {live && <span data-testid={`${testId}-live`} className="font-mono text-[10px] bg-white/90 border border-[#F23645]/60 text-[#131722] px-2 py-1"><span className="inline-block w-1.5 h-1.5 rounded-full bg-[#F23645] animate-pulse mr-1" />LIVE {live.close}</span>}
          {data.source === "demo" && <span className="font-mono text-[10px] text-amber-300 border border-amber-500/40 bg-amber-500/10 px-2 py-1">DEMO DATA</span>}
          {data.source === "stale" && <span className="font-mono text-[10px] text-red-300 border border-red-500/40 px-2 py-1">кэш · источник свечей недоступен</span>}
          {SRC_BADGE[data.source] && <span data-testid={`${testId}-source-badge`} className={`font-mono text-[10px] bg-white/90 border px-2 py-1 ${SRC_BADGE[data.source][1]}`}>{SRC_BADGE[data.source][0]}{data.tvBars ? ` · голубых: ${data.tvBars}` : ""}</span>}
        </div>
      )}
      <Toolbar tf={tf} setTf={setTf} showH4={showH4} setShowH4={setShowH4} showTrades={showTrades} setShowTrades={setShowTrades}
        strategy={strategy} setStrategy={setStrategy} nTrades={trades.length} testId={testId} right={inset.r} drawMode={drawMode} setDrawMode={setDrawMode} tbRef={tbRef} />
      {menu && (
        <TradeMenu menu={menu} onClose={() => setMenu(null)} onOpenTrade={onOpenTrade} hiddenCount={hidden.length}
          onHide={(id) => setHidden((h) => [...h, id])} onShowAll={() => setHidden([])}
          onDeleted={() => setReload((r) => r + 1)} onSettings={() => setPosOpen(true)} />
      )}
      <PositionSettings open={posOpen} onClose={() => setPosOpen(false)} value={pos} onChange={setPos} />
      {!data && !err && <div className="absolute inset-0 grid place-items-center font-mono text-xs text-[#787B86] animate-pulse">загрузка свечей…</div>}
      {err && <div data-testid={`${testId}-error`} className="absolute inset-0 grid place-items-center font-mono text-xs text-red-400">{err}</div>}
    </div>
  );
};

/** Terminal chart with a «на весь экран» button; in full screen it takes the whole window height. */
export const MarketChart = ({ tf: initialTf = "H4", ...props }) => {
  const [tf, setTf] = useState(initialTf);
  const [strategy, setStrategy] = useState("");
  const [drawMode, setDrawMode] = useState(null);
  const st = { tf, setTf, strategy, setStrategy, drawMode, setDrawMode };
  return (
    <ChartBox testId={`${props.testId || "market-chart"}-box`} title={`${props.symbol} · график`} btnClass="bottom-1 right-1" onEsc={() => { if (!drawMode) return false; setDrawMode(null); return true; }}>
      {(full, fh) => <MarketChartView {...props} {...st} height={full ? fh : props.height || 420} />}
    </ChartBox>
  );
};
