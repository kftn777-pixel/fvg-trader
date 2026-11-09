import { SCHEMES } from "./schemes";
import { ChartBox } from "@/components/ChartBox";
import { dodge } from "@/components/chart/PriceLabels";

const W = 360, H = 200, L = 8, RM = 118, T = 12, BM = 14;

const Svg = ({ k, testId, full }) => {
  const s = SCHEMES[k];
  if (!s) return null;
  const n = s.candles.length;
  const ys = [...s.candles.flat(), ...s.lines.map((x) => x.y), ...s.boxes.flatMap((b) => [b.top, b.bottom])];
  const lo = Math.min(...ys) - 2, hi = Math.max(...ys) + 2;
  const step = (W - L - RM) / n;
  const x = (i) => L + step * (i + 0.5);
  const y = (v) => T + ((hi - v) / (hi - lo)) * (H - T - BM);
  const ly = Object.fromEntries(dodge(s.lines.map((ln, i) => ({ i, y: y(ln.y) })), H, 11).map((p) => [p.i, p.ly]));
  return (
    <svg data-testid={testId} viewBox={`0 0 ${W} ${H}`} className={`w-full bg-[#0a0a0a] border border-[#1f1f1f] ${full ? "h-full" : "h-auto max-h-[260px]"}`} role="img" aria-label={`Схема ${k}`}>
      {s.boxes.map((b, i) => (
        <g key={`b${i}`}>
          <rect x={x(b.i0) - step / 2} y={y(b.top)} width={step * (b.i1 - b.i0 + 1)} height={Math.max(y(b.bottom) - y(b.top), 2)} fill={b.color} fillOpacity={0.13} stroke={b.color} strokeOpacity={0.5} strokeDasharray="3 3" />
          <text x={x(b.i0) - step / 2 + 3} y={y(b.top) - 3} fill={b.color} fontSize="9" fontFamily="JetBrains Mono">{b.label}</text>
        </g>
      ))}
      {s.candles.map(([o, h, l, c], i) => {
        const up = c >= o, col = up ? "#10b981" : "#ef4444";
        return (
          <g key={`c${i}`}>
            <line x1={x(i)} x2={x(i)} y1={y(h)} y2={y(l)} stroke={col} strokeWidth="1" />
            <rect x={x(i) - step * 0.3} y={y(Math.max(o, c))} width={step * 0.6} height={Math.max(Math.abs(y(o) - y(c)), 1)} fill={col} />
          </g>
        );
      })}
      {s.lines.map((ln, i) => (
        <g key={`l${i}`}>
          <line x1={ln.x0 != null ? x(ln.x0) - step / 2 : L} x2={ln.x1 != null ? x(ln.x1) + step / 2 : W - RM + 4} y1={y(ln.y)} y2={y(ln.y)} stroke={ln.color} strokeWidth="1.3" strokeDasharray={ln.dash ? "4 3" : undefined} />
          {Math.abs(ly[i] - y(ln.y)) > 1 && <polyline points={`${W - RM + 4},${y(ln.y)} ${W - RM + 7},${ly[i]}`} fill="none" stroke={ln.color} strokeWidth="0.8" />}
          <text x={W - RM + 8} y={ly[i] + 3} fill={ln.color} fontSize="9.5" fontFamily="JetBrains Mono">{ln.label}</text>
        </g>
      ))}
      {s.marks.map((m, i) => {
        const yy = m.dir === "down" ? y(m.y) + 10 : y(m.y) - 6;
        return (
          <g key={`m${i}`}>
            <path d={m.dir === "down" ? `M${x(m.i)} ${y(m.y) + 3} l-3 5 h6 z` : `M${x(m.i)} ${y(m.y) - 3} l-3 -5 h6 z`} fill={m.color} />
            <text x={x(m.i)} y={m.dir === "down" ? yy + 6 : yy - 4} fill={m.color} fontSize="9" textAnchor="middle" fontFamily="JetBrains Mono">{m.text}</text>
          </g>
        );
      })}
    </svg>
  );
};

export const Schematic = ({ k, testId }) => (SCHEMES[k] ? (
  <ChartBox testId={`${testId}-box`} title={`Схема ${k}`}>{(full) => <Svg k={k} testId={full ? `${testId}-full-svg` : testId} full={full} />}</ChartBox>
) : null);
