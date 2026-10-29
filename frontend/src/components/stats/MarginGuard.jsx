import { useEffect, useState } from "react";
import { ShieldCheck } from "lucide-react";
import { fmtDate } from "@/lib/api";
import { Switch } from "@/components/ui/switch";

const SRC = { mt5: "со счёта MT5", manual: "вручную" };
const MODES = [["skip", "Не брать новые"], ["close", "Закрывать худшие"], ["replace", "Заменять худшие"]];
const sg = (x) => `${x > 0 ? "+" : ""}${x}R`;
const money = (x) => `${Number(x).toLocaleString("ru-RU", { maximumFractionDigits: 0 })} $`;
const tone = (x) => (x > 0 ? "text-emerald-400" : x < 0 ? "text-red-400" : "text-neutral-300");
const plural = (n) => (n % 10 === 1 && n % 100 !== 11 ? "сигнал" : [2, 3, 4].includes(n % 10) && ![12, 13, 14].includes(n % 100) ? "сигнала" : "сигналов");

export const Num = ({ label, value, onSave, disabled, testId, src }) => {
  const [v, setV] = useState(String(value));
  useEffect(() => setV(String(value)), [value]);
  return (
    <label className="flex items-center gap-2 text-xs text-neutral-400">{label}
      <input data-testid={testId} value={v} disabled={disabled} onChange={(e) => setV(e.target.value.replace(/[^\d.]/g, ""))}
        onBlur={() => Number(v) !== value && onSave(Number(v))} onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()}
        className="w-16 h-7 bg-[#0a0a0a] border border-[#262626] px-2 font-mono text-xs text-right text-white disabled:opacity-50 focus:outline-none focus:border-[#3b82f6]" />
      {src && <span className="text-[10px] text-neutral-600">{SRC[src]}</span>}
    </label>
  );
};

export const GuardControls = ({ cfg, save }) => (
  <div className="flex flex-wrap items-center gap-4 border-t border-[#1a1a1a] pt-2" data-testid="atsim-guard">
    <Switch data-testid="atsim-guard-toggle" checked={cfg.guard} onCheckedChange={(guard) => save({ guard })} />
    <span className="flex items-center gap-1.5 text-sm text-white"><ShieldCheck className="w-4 h-4 text-emerald-400" />Защита от Margin Call</span>
    <Num label="запас до Margin Call не ниже, %" value={cfg.guard_pct} disabled={!cfg.guard} testId="atsim-guard-pct" onSave={(guard_pct) => save({ guard_pct })} />
    <div className="flex border border-[#262626]" role="group">
      {MODES.map(([k, l]) => (
        <button key={k} data-testid={`atsim-guard-mode-${k}`} disabled={!cfg.guard} onClick={() => k !== cfg.guard_mode && save({ guard_mode: k })}
          className={`h-7 px-3 text-xs transition-colors duration-200 disabled:opacity-40 ${cfg.guard_mode === k ? "bg-[#3b82f6] text-white" : "text-neutral-400 hover:text-white"}`}>{l}</button>
      ))}
    </div>
  </div>
);

const CutTable = ({ rows }) => (
  <div className="overflow-x-auto scroll-thin max-h-72 mt-2">
    <table className="w-full text-xs" data-testid="atsim-guard-table">
      <thead><tr className="text-[10px] uppercase tracking-wider text-neutral-500 text-left">
        {["Закрыта", "Инструмент", "Стратегия", "Сумма R связки", "R при закрытии", "R если держать", "Запас до MC", "Как"].map((h) => <th key={h} className="pb-1 pr-3 font-medium">{h}</th>)}
      </tr></thead>
      <tbody>{rows.map((x, i) => (
        <tr key={`${x.symbol}-${x.t}-${i}`} className="border-t border-[#1a1a1a] font-mono">
          <td className="py-1 pr-3">{fmtDate(x.t)}</td>
          <td className="pr-3">{x.symbol} <span className={x.dir === "long" ? "text-emerald-400" : "text-red-400"}>{x.dir.toUpperCase()}</span></td>
          <td className="pr-3 font-sans">{x.src_ru} · {x.kind}</td>
          <td className={`pr-3 ${tone(x.score)}`}>{sg(x.score)}</td>
          <td className={`pr-3 ${tone(x.r)}`}>{sg(x.r)}</td>
          <td className={`pr-3 ${tone(x.r0)}`}>{sg(x.r0)}</td>
          <td className="pr-3 text-amber-300">{x.dist}%</td>
          <td className="font-sans text-neutral-400">{x.by === "replace" ? "замена на лучший сигнал" : "закрыта защитой"}</td>
        </tr>))}</tbody>
    </table>
  </div>
);

export const GuardReport = ({ g }) => {
  const [open, setOpen] = useState(false);
  if (!g?.on) return null;
  const n = g.closed + g.replaced;
  return (
    <div className="text-xs space-y-1" data-testid="atsim-guard-report">
      <div className="font-mono text-neutral-300">
        Защита {g.pct}% · {g.mode_ru}: пропущено <span className="text-white font-semibold" data-testid="atsim-guard-skipped">{g.skipped}</span> {plural(g.skipped)}
        (<span className={tone(g.skipped_r)}>{sg(g.skipped_r)}</span>) · закрыто досрочно <span className="text-white font-semibold" data-testid="atsim-guard-closed">{g.closed}</span>
        {g.mode === "replace" && <> · заменено <span className="text-white font-semibold" data-testid="atsim-guard-replaced">{g.replaced}</span></>}
      </div>
      {n > 0 && <div className="font-mono text-neutral-400" data-testid="atsim-guard-result">
        Закрытые защитой: <span className={tone(g.r_closed)}>{sg(g.r_closed)}</span> при закрытии против <span className={tone(g.r_held)}>{sg(g.r_held)}</span>, если держать до конца · {money(g.pnl_closed)}
      </div>}
      {n > 0 && <button data-testid="atsim-guard-table-toggle" onClick={() => setOpen(!open)} className="text-[#3b82f6] hover:underline">{open ? "Скрыть закрытые защитой" : `Показать закрытые защитой (${Math.min(n, 300)})`}</button>}
      {open && <CutTable rows={g.rows} />}
    </div>
  );
};

export const PricesNote = ({ p }) => {
  if (!p) return null;
  return (
    <div className="text-[11px] font-mono text-neutral-500" data-testid="atsim-prices">
      {p.loading ? <span className="text-amber-300">Загружаю историю цен H4 для расчёта маржи: осталось {p.left} — результат обновится сам</span>
        : <>Цены H4 для маржи: {p.covered} из {p.symbols} инструментов покрыты полностью{p.failed ? ` · не загрузились ${p.failed}` : ""} · переносятся вместе с данными</>}
    </div>
  );
};
