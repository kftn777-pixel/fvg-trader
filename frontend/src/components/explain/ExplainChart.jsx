import { useEffect, useRef, useState } from "react";
import { createChart, LineStyle } from "lightweight-charts";
import { ChartBox } from "@/components/ChartBox";
import { PriceLabels, MarkLabels, placeMarks, markOffset } from "@/components/chart/PriceLabels";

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

const Inner = ({ chart, height, testId }) => {
  const ref = useRef(null);
  const [lab, setLab] = useState({ w: 0, h: 0, items: [], marks: [] });
  useEffect(() => {
    if (!ref.current || !chart?.bars?.length) return undefined;
    const c = createChart(ref.current, { ...OPTS, height, width: ref.current.clientWidth });
    const px = chart.bars[0].c, prec = px < 10 ? 5 : px < 1000 ? 3 : 2;
    const s = c.addCandlestickSeries({ priceFormat: { type: "price", precision: prec, minMove: 1 / 10 ** prec }, upColor: "#10b981", downColor: "#ef4444", wickUpColor: "#10b981", wickDownColor: "#ef4444", borderVisible: false });
    s.setData(chart.bars.map((b) => ({ time: b.t, open: b.o, high: b.h, low: b.l, close: b.c })));
    chart.lines.forEach((l) => s.createPriceLine({ price: l.price, color: l.color, lineWidth: 1, lineStyle: l.dash ? LineStyle.Dashed : LineStyle.Solid, axisLabelVisible: true, title: "" }));
    const t0 = chart.bars[0].t, t1 = chart.bars[chart.bars.length - 1].t;
    chart.boxes.forEach((b) => boxSeries(c, { ...b, t0: Math.max(b.t0, t0), t1: Math.min(Math.max(b.t1, b.t0 + 1), t1) }));
    const snap = (t) => chart.bars.reduce((best, b) => (Math.abs(b.t - t) < Math.abs(best - t) ? b.t : best), t0);
    const marks = chart.marks.map((m) => ({ time: snap(m.t), position: m.pos === "above" ? "aboveBar" : "belowBar", color: m.color, shape: m.pos === "above" ? "arrowDown" : "arrowUp", text: m.text }));
    s.setMarkers(marks.map(({ text, ...m }) => m));
    c.timeScale().fitContent();
    let alive = true;
    const place = () => {
      if (!alive || !ref.current) return;
      const w = ref.current.clientWidth - c.priceScale("right").width();
      const bar = (t) => chart.bars.find((b) => b.t === t);
      setLab({ w, h: height - c.timeScale().height(),
        items: chart.lines.map((l) => ({ y: s.priceToCoordinate(l.price), text: l.label, color: l.color })),
        marks: placeMarks(marks.map((m) => {
          const b = bar(m.time), x = c.timeScale().timeToCoordinate(m.time), above = m.position === "aboveBar";
          const y = b ? s.priceToCoordinate(above ? b.h : b.l) : null;
          return x == null || y == null || x < 0 || x > w || !m.text ? null : { x, y, above, text: m.text, color: m.color };
        }).filter(Boolean), { off: markOffset(c.timeScale().options().barSpacing), max: height - c.timeScale().height() }) });
    };
    c.timeScale().subscribeVisibleLogicalRangeChange(place);
    const ro = new ResizeObserver(() => { c.applyOptions({ width: ref.current?.clientWidth || 600 }); requestAnimationFrame(place); });
    ro.observe(ref.current);
    const tm = setTimeout(place, 60);
    return () => { alive = false; clearTimeout(tm); ro.disconnect(); c.timeScale().unsubscribeVisibleLogicalRangeChange(place); c.remove(); };
  }, [chart, height]);
  return (
    <div className="relative w-full border border-[#262626]" style={{ height }}>
      <div ref={ref} className="absolute inset-0" />
      {lab.w > 0 && <MarkLabels marks={lab.marks} width={lab.w} height={lab.h} testId={`${testId}-marks`} />}
      {lab.w > 0 && <PriceLabels labels={lab.items} width={lab.w} height={lab.h} testId={`${testId}-labels`} dark />}
    </div>
  );
};

/** Names of the price lines are spread apart at the right edge (thin leader lines to their price) and repeated in the legend. */
export const ExplainChart = ({ chart, height = 380, testId = "explain-chart" }) => (
  <div>
    <ChartBox testId={testId} title="Сделка на графике">{(full, fh) => <Inner chart={chart} height={full ? fh : height} testId={testId} />}</ChartBox>
    {chart?.lines?.length > 0 && (
      <div className="flex flex-wrap gap-x-4 gap-y-1 mt-2 text-[11px] font-mono" data-testid={`${testId}-legend`}>
        {chart.lines.map((l) => <span key={`${l.label}-${l.price}`} style={{ color: l.color }}>━ {l.label} {l.price}</span>)}
      </div>
    )}
  </div>
);
