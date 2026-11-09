import { useEffect, useRef } from "react";
import { createChart, LineStyle } from "lightweight-charts";

const OPTS = {
  layout: { background: { color: "#0a0a0a" }, textColor: "#a3a3a3", fontFamily: "JetBrains Mono" },
  grid: { vertLines: { color: "#161616" }, horzLines: { color: "#161616" } },
  rightPriceScale: { borderColor: "#262626" }, timeScale: { borderColor: "#262626", timeVisible: true },
};

const boxSeries = (chart, b) => {
  for (const v of [b.top, b.bottom]) {
    const s = chart.addLineSeries({ color: b.color, lineWidth: 1, lineStyle: LineStyle.Dashed, lastValueVisible: false, priceLineVisible: false, crosshairMarkerVisible: false });
    s.setData([{ time: b.t0, value: v }, { time: b.t1, value: v }]);
  }
};

export const ExplainChart = ({ chart, height = 380, testId }) => {
  const ref = useRef(null);
  useEffect(() => {
    if (!ref.current || !chart?.bars?.length) return undefined;
    const c = createChart(ref.current, { ...OPTS, height, width: ref.current.clientWidth });
    const px = chart.bars[0].c, prec = px < 10 ? 5 : px < 1000 ? 3 : 2;
    const s = c.addCandlestickSeries({ priceFormat: { type: "price", precision: prec, minMove: 1 / 10 ** prec }, upColor: "#10b981", downColor: "#ef4444", wickUpColor: "#10b981", wickDownColor: "#ef4444", borderVisible: false });
    s.setData(chart.bars.map((b) => ({ time: b.t, open: b.o, high: b.h, low: b.l, close: b.c })));
    chart.lines.forEach((l) => s.createPriceLine({ price: l.price, color: l.color, lineWidth: 1, lineStyle: l.dash ? LineStyle.Dashed : LineStyle.Solid, axisLabelVisible: true, title: l.label }));
    const t0 = chart.bars[0].t, t1 = chart.bars[chart.bars.length - 1].t;
    chart.boxes.forEach((b) => boxSeries(c, { ...b, t0: Math.max(b.t0, t0), t1: Math.min(Math.max(b.t1, b.t0 + 1), t1) }));
    const snap = (t) => chart.bars.reduce((best, b) => (Math.abs(b.t - t) < Math.abs(best - t) ? b.t : best), t0);
    s.setMarkers(chart.marks.map((m) => ({ time: snap(m.t), position: m.pos === "above" ? "aboveBar" : "belowBar", color: m.color, shape: m.pos === "above" ? "arrowDown" : "arrowUp", text: m.text })));
    c.timeScale().fitContent();
    const ro = new ResizeObserver(() => c.applyOptions({ width: ref.current?.clientWidth || 600 }));
    ro.observe(ref.current);
    return () => { ro.disconnect(); c.remove(); };
  }, [chart, height]);
  return <div ref={ref} data-testid={testId} className="w-full border border-[#262626]" style={{ height }} />;
};
