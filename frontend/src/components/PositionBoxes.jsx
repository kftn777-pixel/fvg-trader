import { fmtPrice } from "@/lib/api";

export const POS = { stop: "#6d84cc", target: "#9b9b9b" };

const pipSize = (s) => (s.startsWith("XAU") ? 0.1 : s.endsWith("JPY") ? 0.01 : 0.0001);
const n2 = (v, d = 1) => Number(v).toLocaleString("ru-RU", { maximumFractionDigits: d, minimumFractionDigits: d });

export const positionText = (tr, symbol, account, lastClose) => {
  const risk = Math.abs(tr.entry - tr.sl);
  const reward = Math.abs(tr.tp - tr.entry);
  const qty = risk ? (account * ((tr.risk_pct || 1) / 100)) / risk : 0;
  const pip = pipSize(symbol);
  const leg = (d) => `${fmtPrice(d, symbol).replace(".", ",")} (${n2((d / tr.entry) * 100, 3)}%) ${n2(d / pip)}, Количество: ${n2(qty, 2)}`;
  const dir = tr.direction === "long" ? 1 : -1;
  const closed = tr.status === "closed";
  const px = closed ? (tr.exit_price ?? tr.entry) : lastClose;
  const pnl = (px - tr.entry) * dir * qty;
  const r = closed ? tr.result_r : risk ? ((px - tr.entry) * dir) / risk : 0;
  return {
    stop: `Стоп: ${leg(risk)}`,
    target: `Цель: ${leg(reward)}`,
    mid: `${closed ? "Закр." : "Откр."} поз. ПР/УБ: ${n2(pnl, 2)} (${r > 0 ? "+" : ""}${n2(r ?? 0, 2)}R), Количество: ${n2(qty, 2)}`,
    rr: `Соотношение риск/прибыль: ${risk ? n2(reward / risk, 2) : "—"}`,
  };
};

const Label = ({ x, y, w, color, text, up, testId }) => (
  <div data-testid={testId} className="absolute flex justify-center pointer-events-none" style={{ left: x, width: Math.max(w, 160), top: up ? y - 18 : y + 2 }}>
    <span className="px-1.5 py-[1px] text-[11px] text-white whitespace-nowrap rounded-[2px]" style={{ background: color }}>{text}</span>
  </div>
);

const Handle = ({ x, y, kind, onDragStart, b }) => (
  <div data-testid={`drag-handle-${kind}`} onMouseDown={(e) => onDragStart(e, b, kind)} title={kind === "sl" ? "Тяните, чтобы сдвинуть стоп" : "Тяните, чтобы сдвинуть тейк"}
    className="absolute pointer-events-auto cursor-ns-resize w-2.5 h-2.5 bg-white border-2 rounded-[2px] hover:scale-125 transition-transform"
    style={{ left: x - 5, top: y - 5, borderColor: kind === "sl" ? POS.stop : "#434651" }} />
);

export const PositionBoxes = ({ boxes, symbol, account, lastClose, showLabels, focusId, onDragStart }) => boxes.map((b) => {
  const has = b.ytp != null && b.ysl != null;
  const w = Math.max(b.x2 - b.x1, 2);
  const focus = b.tr.id === focusId || b.tr.status === "open" || b.tr.status === "pending";
  const t = has && showLabels && focus ? positionText(b.tr, symbol, account, lastClose) : null;
  return (
    <div key={`tb${b.key}`} data-testid="trade-position-box">
      {has && (
        <>
          <div className="absolute" style={{ left: b.x1, width: w, top: Math.min(b.ye, b.ytp), height: Math.abs(b.ytp - b.ye), background: `${POS.target}99` }} />
          <div className="absolute" style={{ left: b.x1, width: w, top: Math.min(b.ye, b.ysl), height: Math.abs(b.ysl - b.ye), background: `${POS.stop}6e` }} />
          <div className="absolute" style={{ left: b.x1, width: w, top: b.ye, height: 1, background: "#787B86" }} />
        </>
      )}
      {has && onDragStart && (b.tr.status === "open" || b.tr.status === "pending") && (
        <>
          <Handle b={b} kind="sl" x={b.x1 + w / 2} y={b.ysl} onDragStart={onDragStart} />
          <Handle b={b} kind="tp" x={b.x1 + w / 2} y={b.ytp} onDragStart={onDragStart} />
        </>
      )}
      {t && (
        <>
          <Label testId="position-label-stop" x={b.x1} y={b.ysl} w={w} color={POS.stop} text={t.stop} up={b.ysl < b.ye} />
          <Label testId="position-label-target" x={b.x1} y={b.ytp} w={w} color={POS.target} text={t.target} up={b.ytp < b.ye} />
          <div data-testid="position-label-mid" className="absolute pointer-events-none" style={{ left: b.x1, top: b.ye + 2 }}>
            <div className="px-1.5 py-[1px] text-[11px] text-white whitespace-nowrap rounded-[2px]" style={{ background: "#787B86" }}>{t.mid}</div>
            <div className="px-1.5 py-[1px] text-[11px] text-white whitespace-nowrap rounded-[2px] mt-[1px] inline-block" style={{ background: "#787B86" }}>{t.rr}</div>
          </div>
        </>
      )}
    </div>
  );
});

export const hitBox = (boxes, x, y) => boxes.find((b) => {
  const ys = [b.ye, b.ytp, b.ysl].filter((v) => v != null);
  return x >= b.x1 - 4 && x <= Math.max(b.x2, b.x1 + 6) + 4 && y >= Math.min(...ys) - 8 && y <= Math.max(...ys) + 8;
});
