const GAP = 18;

/** Spreads labels vertically so none covers another (keeps order by price, stays inside min..max). */
export const dodge = (items, max, gap = GAP, min = 0) => {
  const s = items.filter((it) => it.y != null && it.y >= 0 && it.y <= max).map((it) => ({ ...it, ly: Math.max(it.y, min + gap / 2) })).sort((a, b) => a.y - b.y);
  for (let k = 1; k < s.length; k++) if (s[k].ly < s[k - 1].ly + gap) s[k].ly = s[k - 1].ly + gap;
  const over = s.length ? s[s.length - 1].ly - (max - gap / 2) : 0;
  if (over > 0) {
    s[s.length - 1].ly -= over;
    for (let k = s.length - 2; k >= 0; k--) if (s[k].ly > s[k + 1].ly - gap) s[k].ly = s[k + 1].ly - gap;
  }
  return s;
};

/** Text of chart markers: above/below its bar (off = clearance for the marker shape, grows with bar spacing), stepping further away
 *  while it would cover another; a text that still collides after 10 steps or leaves min..max is left out (its arrow/circle stays). */
export const markOffset = (barSpacing) => 14 + Math.min(barSpacing || 6, 40) * 0.6;

export const placeMarks = (items, { off = 22, min = 0, max = Infinity, step = 14 } = {}) => {
  const placed = [];
  const hit = (x, y, w) => placed.some((p) => Math.abs(p.x - x) < (p.w + w) / 2 + 2 && Math.abs(p.y - y) < step);
  return [...items].sort((a, b) => a.x - b.x).map((m) => {
    const w = m.text.length * 6 + 6, dir = m.above ? -1 : 1;
    let y = m.y + dir * off;
    for (let k = 0; k < 10 && hit(m.x, y, w); k++) y += dir * step;
    if (hit(m.x, y, w) || y - 6 < min || y + 6 > max) return null;
    placed.push({ x: m.x, y, w });
    return { ...m, ly: y, w, off };
  }).filter(Boolean);
};

export const MarkLabels = ({ marks, width, height, testId = "mark-labels" }) => (
  <div className="pointer-events-none absolute left-0 top-0 z-[6]" style={{ width, height }} data-testid={testId}>
    <svg className="absolute inset-0" width={width} height={height}>
      {marks.filter((m) => Math.abs(m.ly - m.y) > m.off + 2).map((m, i) => (
        <line key={`ml${i}`} x1={m.x} y1={m.y + (m.above ? -m.off + 8 : m.off - 8)} x2={m.x} y2={m.ly + (m.above ? 6 : -6)} stroke={m.color} strokeWidth="1" strokeOpacity="0.6" />
      ))}
    </svg>
    {marks.map((m, i) => (
      <span key={`mt${i}`} data-testid={`${testId}-item`} className="absolute font-mono text-[10px] leading-none whitespace-nowrap text-center"
        style={{ left: m.x - m.w / 2, width: m.w, top: m.ly - 6, color: m.color }}>{m.text}</span>
    ))}
  </div>
);

/** Labels of price lines / zones at the right edge of the plot; a moved label gets a thin leader line to its price. */
export const PriceLabels = ({ labels, width, height, top = 0, testId = "price-labels", dark = false }) => {
  const xs = width - 6;
  const placed = dodge(labels, height, GAP, top);
  const bg = dark ? "rgba(10,10,10,0.85)" : "rgba(255,255,255,0.9)";
  return (
    <div className="pointer-events-none absolute left-0 top-0 z-[6]" style={{ width, height }} data-testid={testId}>
      <svg className="absolute inset-0" width={width} height={height}>
        {placed.filter((p) => Math.abs(p.ly - p.y) > 2).map((p, i) => (
          <polyline key={`ld${i}`} points={`${xs - 4},${p.ly} ${xs},${p.y} ${width},${p.y}`} fill="none" stroke={p.color} strokeWidth="1" strokeOpacity="0.8" />
        ))}
      </svg>
      {placed.map((p, i) => (
        <span key={`lb${i}`} data-testid={`${testId}-item`} className="absolute font-mono text-[10px] leading-none px-1 py-[2px] whitespace-nowrap"
          style={{ right: width - xs + 6, top: p.ly - 7, color: p.color, background: bg, border: `1px solid ${p.color}55` }}>{p.text}</span>
      ))}
    </div>
  );
};
