const SRC = {
  mt5: ["MT5", "реальная сумма со счёта MT5 (с комиссией и свопом)", "text-emerald-300"],
  bybit: ["Bybit", "реальная сумма со счёта Bybit", "text-emerald-300"],
  sim: ["модель", "бэктест с условиями брокера: лот, спред, проскальзывание, комиссия, своп", "text-sky-300"],
  calc: ["≈ R×риск", "расчёт: итог в R × фиксированный риск (депозит бэктеста × риск автоторговли)", "text-neutral-500"],
  open: ["открыта", "позиция у брокера ещё открыта", "text-amber-300"],
};
const BASIS = {
  bt: "риск = % от баланса «Как в автоторговле» на момент входа",
  mt5: "риск = % от баланса счёта MT5 на момент входа (с учётом роста)",
  paper: "риск = % от расчётного баланса на момент входа: депозит + закрытые живые сделки",
};
const GROW = ["≈ % баланса", "text-sky-400"];

const money = (v) => (v == null ? "—" : `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toLocaleString("ru-RU", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`);
const tone = (v) => (v > 0 ? "text-emerald-400" : v < 0 ? "text-red-400" : "text-neutral-400");

export const MONEY_HEADERS = ["Итог $", "Тейк $", "Стоп $", "Комиссия $", "Лот", "Плечо"];

export const MoneyCells = ({ m, i }) => {
  if (!m) return MONEY_HEADERS.map((h) => <td key={h} className="px-3 py-2 text-xs text-neutral-600">—</td>);
  const [base, baseHint, baseCls] = SRC[m.usd_src] || SRC.calc;
  const grow = m.usd_src === "calc" && BASIS[m.basis];
  const [label, cls] = grow ? GROW : [base, baseCls];
  const hint = `${grow ? `расчёт: итог в R × риск ${m.risk_usd} $ — ${BASIS[m.basis]}` : baseHint}${m.usd_src === "sim" && BASIS[m.basis] ? ` · лот под ${BASIS[m.basis]}` : ""}`;
  return (
    <>
      <td className="px-3 py-2 whitespace-nowrap" title={hint} data-testid={`journal-usd-${i}`}>
        <div className={`font-mono text-xs font-semibold ${tone(m.usd)}`}>{money(m.usd)}</div>
        <div className={`text-[9px] uppercase tracking-wider ${cls}`} data-testid={`journal-usd-src-${i}`}>{label}</div>
      </td>
      <td className="px-3 py-2 font-mono text-xs text-emerald-300 whitespace-nowrap" data-testid={`journal-tp-usd-${i}`}>{money(m.tp_usd)}</td>
      <td className="px-3 py-2 font-mono text-xs text-red-300 whitespace-nowrap" data-testid={`journal-sl-usd-${i}`}>{money(m.sl_usd)}</td>
      <td className="px-3 py-2 font-mono text-xs text-neutral-400 whitespace-nowrap" data-testid={`journal-comm-${i}`}>{m.comm_usd == null ? "—" : money(m.comm_usd || 0)}</td>
      <td className="px-3 py-2 font-mono text-xs text-neutral-400" data-testid={`journal-lots-${i}`}>{m.lots ?? "—"}</td>
      <td className="px-3 py-2 font-mono text-xs text-neutral-400 whitespace-nowrap" data-testid={`journal-lev-${i}`}>{m.lev || "—"}</td>
    </>
  );
};
