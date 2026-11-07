import { TrendingUp, TrendingDown } from "lucide-react";
import { STRATEGY_NAMES, stratLabel } from "@/lib/api";
import { signed } from "./Charts";

const ACCENT = { S1: "#eab308", S2: "#f97316", S3: "#f97316", "R-A": "#a855f7", "R-C": "#3b82f6" };
const DESC = { S1: "Вход по коррекции недельного тренда на H4 FVG", S2: "Продолжение тренда, этап 2", S3: "Продолжение тренда, этап 3",
  "R-A": "Боковик: агрессивный вход от границы", "R-C": "Боковик: консервативный вход с подтверждением" };

export const Explainer = ({ d }) => {
  const wr = d.total.winrate;
  const per100 = Math.round(d.total.avg_r * 100);
  return (
    <div className="grid lg:grid-cols-5 border border-[#262626] bg-[#0d0d0d]" data-testid="showcase-explainer">
      <div className="lg:col-span-2 p-6 sm:p-8 border-b lg:border-b-0 lg:border-r border-[#262626] bg-[#eab308]/[0.06]">
        <div className="text-[11px] uppercase tracking-[0.2em] text-[#eab308]">Почему это работает</div>
        <h2 className="font-display font-black text-3xl sm:text-4xl tracking-tight mt-3 leading-tight">Почему {Math.round(wr)}% побед — это прибыль</h2>
      </div>
      <div className="lg:col-span-3 p-6 sm:p-8 grid sm:grid-cols-3 gap-6">
        <div><div className="font-mono text-3xl text-red-400">−1R</div><p className="text-sm text-neutral-400 mt-2">Убыток всегда ограничен стопом: одна неудачная сделка стоит ровно 1 риск.</p></div>
        <div><div className="font-mono text-3xl text-emerald-400">+{d.avg_win_r}R</div><p className="text-sm text-neutral-400 mt-2">Средняя прибыльная сделка приносит в {Math.round(d.avg_win_r)} раз больше, чем теряет убыточная.</p></div>
        <div><div className="font-mono text-3xl text-[#eab308]">{signed(per100, 0, "R")}</div><p className="text-sm text-neutral-400 mt-2">Итог на каждые 100 сделок. Многие сделки закрываются в безубыток — капитал защищён.</p></div>
      </div>
    </div>
  );
};

const Stat = ({ k, v, tone = "text-white" }) => <div><div className="text-[10px] uppercase tracking-wider text-neutral-500">{k}</div><div className={`font-mono text-sm mt-0.5 ${tone}`}>{v}</div></div>;

export const StrategyCards = ({ d }) => (
  <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-4" data-testid="showcase-strategies">
    {Object.entries(d.by_strategy).map(([k, m]) => (
      <div key={k} data-testid={`showcase-strategy-${k}`} className="bg-[#111111] border border-[#262626] border-t-2 p-5 hover:-translate-y-0.5 transition-transform duration-200" style={{ borderTopColor: ACCENT[k] || "#3b82f6" }}>
        <div className="font-display font-bold">{STRATEGY_NAMES[k] || k}</div>
        <p className="text-xs text-neutral-500 mt-1 min-h-[2rem]">{DESC[k]}</p>
        <div className="font-mono text-2xl text-emerald-400 mt-3">{signed(m.total_r, 0, "R")}</div>
        <div className="grid grid-cols-4 gap-2 mt-4 pt-4 border-t border-[#1f1f1f]">
          <Stat k="Сделок" v={m.n} /><Stat k="Винрейт" v={`${m.winrate}%`} /><Stat k="PF" v={m.pf} tone="text-[#eab308]" /><Stat k="Ср. R" v={signed(m.avg_r, 2)} />
        </div>
      </div>
    ))}
  </div>
);

export const AssetBreakdown = ({ d }) => {
  const max = Math.max(...Object.values(d.by_group).map((m) => Math.abs(m.total_r)), 1);
  return (
    <div className="grid grid-cols-2 md:grid-cols-4 gap-4" data-testid="showcase-groups">
      {Object.entries(d.by_group).map(([g, m]) => (
        <div key={g} className="bg-[#111111] border border-[#262626] p-5" data-testid={`showcase-group-${g}`}>
          <div className="text-sm text-neutral-300">{g}</div>
          <div className={`font-mono text-2xl mt-2 ${m.total_r >= 0 ? "text-emerald-400" : "text-red-400"}`}>{signed(m.total_r, 0, "R")}</div>
          <div className="h-1 bg-[#1f1f1f] mt-3"><div className={`h-1 ${m.total_r >= 0 ? "bg-emerald-500" : "bg-red-500"}`} style={{ width: `${(Math.abs(m.total_r) / max) * 100}%` }} /></div>
          <div className="text-xs font-mono text-neutral-500 mt-2">{m.n} сделок · PF {m.pf} · WR {m.winrate}%</div>
        </div>
      ))}
    </div>
  );
};

export const BestTrades = ({ d }) => (
  <div className="bg-[#111111] border border-[#262626] overflow-x-auto scroll-thin" data-testid="showcase-best">
    <table className="w-full text-sm font-mono">
      <thead><tr className="text-[11px] uppercase tracking-wider text-neutral-500 text-left border-b border-[#262626]">
        {["#", "Инструмент", "Стратегия", "Сторона", "Дата", "Результат"].map((h) => <th key={h} className="px-4 py-3 font-normal">{h}</th>)}
      </tr></thead>
      <tbody>{d.best.map((t, i) => (
        <tr key={`${t.symbol}-${t.date}-${i}`} className="border-b border-[#1a1a1a] hover:bg-[#151515] transition-colors duration-150" data-testid={`showcase-best-${i}`}>
          <td className="px-4 py-2.5 text-neutral-600">{String(i + 1).padStart(2, "0")}</td>
          <td className="px-4"><span className="text-white">{t.symbol}</span>{t.name !== t.symbol && <span className="text-neutral-500 text-xs ml-2 font-sans">{t.name}</span>}</td>
          <td className="px-4 text-neutral-400">{stratLabel(t.strategy)}</td>
          <td className="px-4">{t.direction === "long" ? <span className="text-emerald-400 inline-flex items-center gap-1"><TrendingUp className="w-3.5 h-3.5" />Long</span> : <span className="text-red-400 inline-flex items-center gap-1"><TrendingDown className="w-3.5 h-3.5" />Short</span>}</td>
          <td className="px-4 text-neutral-500">{t.date}</td>
          <td className="px-4 text-emerald-400 font-bold">{signed(t.r, 1, "R")}</td>
        </tr>
      ))}</tbody>
    </table>
  </div>
);
