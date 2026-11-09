// Illustrative schemes of every strategy (arbitrary price scale): candles [o, h, l, c] + levels, zones and marks.
const B = { entry: "#3b82f6", sl: "#ef4444", tp: "#10b981", fvg: "#eab308", frac: "#a855f7", range: "#a3a3a3" };

export const SCHEMES = {
  S1: {
    candles: [[70, 72, 66, 67], [67, 68, 62, 63], [63, 65, 60, 64], [64, 65, 58, 59], [59, 60, 52, 54], [54, 58, 53, 57], [57, 62, 56.5, 61.5],
      [61.5, 64, 60.5, 63.5], [63.5, 68, 63, 67.5], [67.5, 73, 67, 72.5], [72.5, 79, 72, 78], [78, 84, 77, 83], [83, 90, 82, 89]],
    lines: [{ y: 55, color: B.frac, label: "W фрактал", dash: true, x1: 5 }, { y: 63.5, color: B.entry, label: "вход по рынку", x0: 7 },
      { y: 51, color: B.sl, label: "стоп за H4 фракталом", x0: 7 }, { y: 88.5, color: B.tp, label: "тейк 1:2", x0: 7 }],
    boxes: [{ i0: 5, i1: 9, top: 60.5, bottom: 58, color: B.fvg, label: "H4 FVG" }],
    marks: [{ i: 4, y: 52, text: "снятие фрактала", dir: "down", color: B.frac }, { i: 7, y: 64, text: "сигнал", dir: "up", color: B.entry }],
  },
  S2: {
    candles: [[50, 52, 48, 49], [49, 50, 46, 47], [47, 52, 46.5, 51.5], [51.5, 58, 51, 57.5], [57.5, 59, 56, 58.5], [58.5, 64, 58, 63.5],
      [63.5, 66, 62, 65.5], [65.5, 66, 61.5, 62.5], [62.5, 68, 62, 67.5], [67.5, 73, 67, 72.5], [72.5, 78.5, 72, 78]],
    lines: [{ y: 62, color: B.entry, label: "лимитка на FVG", x0: 6 }, { y: 58, color: B.sl, label: "стоп за свечой i−2", x0: 6 }],
    boxes: [{ i0: 0, i1: 3, top: 55, bottom: 52, color: B.range, label: "D FVG пробит телом" }, { i0: 4, i1: 8, top: 62, bottom: 59, color: B.fvg, label: "H4 FVG" },
      { i0: 8, i1: 10, top: 81, bottom: 78, color: B.tp, label: "W FVG — тейк" }],
    marks: [{ i: 3, y: 58, text: "D закрылась за зоной", dir: "up", color: B.range }, { i: 7, y: 61.5, text: "исполнение", dir: "down", color: B.entry }],
  },
  S3: {
    candles: [[40, 43, 39, 42], [42, 45, 41, 44], [44, 46, 42.5, 45.5], [45.5, 47, 44, 44.5], [44.5, 52, 44, 51.5], [51.5, 53, 49.5, 52.5],
      [52.5, 53, 49, 50], [50, 55, 49.8, 54.5], [54.5, 59, 54, 58.5], [58.5, 63, 58, 62.5], [62.5, 66.5, 62, 66]],
    lines: [{ y: 66, color: B.frac, label: "W фрактал — тейк", dash: true }, { y: 49.5, color: B.entry, label: "лимитка на FVG", x0: 5 },
      { y: 46, color: B.sl, label: "стоп за свечой i−2", x0: 5 }],
    boxes: [{ i0: 3, i1: 7, top: 49.5, bottom: 47, color: B.fvg, label: "H4 FVG по тренду" }],
    marks: [{ i: 6, y: 49, text: "исполнение", dir: "down", color: B.entry }, { i: 1, y: 45, text: "тренд W", dir: "up", color: B.tp }],
  },
  "R-A": {
    candles: [[50, 55, 48, 54], [54, 59, 53, 57], [57, 58, 50, 51], [51, 53, 46, 47], [47, 52, 45.5, 51], [51, 57, 50, 56], [56, 59.5, 55, 58],
      [58, 63.5, 57.5, 58.5], [58.5, 59, 54, 55], [55, 56, 50, 51], [51, 52, 46, 46.5], [46.5, 47, 44.5, 45.5]],
    lines: [{ y: 58.5, color: B.entry, label: "вход по рынку", x0: 7 }, { y: 64.3, color: B.sl, label: "стоп за фитилём", x0: 7 }, { y: 45, color: B.tp, label: "тейк — низ диапазона", x0: 7 }],
    boxes: [{ i0: 0, i1: 7, top: 60, bottom: 45, color: B.range, label: "диапазон H4" }],
    marks: [{ i: 7, y: 63.5, text: "девиация", dir: "up", color: B.sl }],
  },
  "R-C": {
    candles: [[50, 55, 48, 54], [54, 59, 53, 57], [57, 58, 50, 51], [51, 53, 46, 47], [47, 52, 45.5, 51], [51, 57, 50, 56], [56, 59.5, 55, 58],
      [58, 63.5, 57.5, 58.5], [58.5, 60.5, 57, 57.5], [57.5, 58, 52, 52.5], [52.5, 53, 47, 47.5], [47.5, 48, 44.5, 45.5]],
    lines: [{ y: 60, color: B.entry, label: "лимитка на границе", x0: 7 }, { y: 64.3, color: B.sl, label: "стоп за фитилём", x0: 7 }, { y: 45, color: B.tp, label: "тейк — низ диапазона", x0: 7 }],
    boxes: [{ i0: 0, i1: 7, top: 60, bottom: 45, color: B.range, label: "диапазон H4" }],
    marks: [{ i: 7, y: 63.5, text: "девиация", dir: "up", color: B.sl }, { i: 8, y: 60.5, text: "возврат к границе", dir: "up", color: B.entry }],
  },
  BO: {
    candles: [[60, 61, 56, 57], [57, 58, 53, 54], [54, 55, 51, 52], [52, 53, 48.5, 51], [51, 53, 50, 52.5], [52.5, 55.5, 52, 55], [55, 57, 54.5, 56.5],
      [56.5, 61, 56, 60.5], [60.5, 65, 60, 64.5], [64.5, 69.5, 64, 69], [69, 74.5, 68.5, 74]],
    lines: [{ y: 50, color: B.frac, label: "W фрактал", dash: true, x1: 4 }, { y: 56.5, color: B.entry, label: "вход по рынку", x0: 6 },
      { y: 48, color: B.sl, label: "стоп за H4 фракталом", x0: 6 }, { y: 73.5, color: B.tp, label: "тейк — D/W FVG", x0: 6 }],
    boxes: [{ i0: 4, i1: 8, top: 54.5, bottom: 53, color: B.fvg, label: "первый H4 FVG" }],
    marks: [{ i: 3, y: 48.5, text: "ложный пробой", dir: "down", color: B.frac }, { i: 6, y: 57, text: "подтверждение", dir: "up", color: B.entry }],
  },
};
