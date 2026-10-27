import { useState } from "react";
import { Ban, Power, RotateCcw } from "lucide-react";
import { STRATEGIES } from "@/lib/api";

const METRICS = [
  ["usd", "Прибыль $"], ["winrate", "Винрейт %"], ["avg_r", "Средний R"], ["expectancy", "Матожидание"], ["pf", "PF"], ["n", "Сделок"],
];

const scale = (metric, v, maxUsd) => {
  if (metric === "usd") {
    if (!v) return "#262626";
    const k = Math.min(1, Math.abs(v) / (maxUsd || 1));
    return v < 0 ? `rgba(220,38,38,${0.3 + 0.6 * k})` : `rgba(16,185,129,${0.25 + 0.6 * k})`;
  }
  const ranges = { winrate: [25, 60], avg_r: [-0.5, 0.6], expectancy: [-0.5, 0.6], pf: [0.5, 2.2] };
  if (metric === "n") return `rgba(59,130,246,${Math.min(0.15 + v / 60, 0.9)})`;
  const [a, b] = ranges[metric];
  const x = Math.max(0, Math.min(1, (v - a) / (b - a)));
  const r = Math.round(127 - x * 107), g = Math.round(29 + x * 110), bl = Math.round(29 + x * 45);
  return `rgb(${r},${g},${bl})`;
};

export const usdFmt = (v) => `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v || 0).toLocaleString("ru-RU", { maximumFractionDigits: 0 })}`;
const fmt = (m, v) => (m === "usd" ? usdFmt(v) : m === "winrate" ? v.toFixed(0) : m === "n" ? v : v.toFixed(2));
const OFF_BG = "repeating-linear-gradient(45deg,#121212 0 6px,#1b1b1b 6px 12px)";

const Toggle = ({ id, off, onClick }) => (
  <button data-testid={`heatmap-toggle-${id}`} title={off ? "Включить торговлю по связке" : "Отключить торговлю по связке"}
    onClick={(e) => { e.stopPropagation(); onClick(); }}
    className={`absolute left-0.5 top-0.5 p-0.5 rounded-sm transition-opacity duration-150 ${off ? "opacity-100 text-red-400 hover:text-emerald-400" : "opacity-0 group-hover:opacity-100 text-white/80 hover:text-red-300"} bg-black/40`}>
    <Power className="w-3 h-3" />
  </button>
);

const Cell = ({ p, s, c, off, metric, maxUsd, onCell, onToggle }) => {
  const id = `${p}-${s}`;
  if (!c && !off) return <div className="bg-[#0d0d0d] border border-[#1a1a1a]" />;
  const tip = c ? `${p} · ${s}${off ? " · ОТКЛЮЧЕНО (вся история связки, без фильтров автоторговли)" : ""}\nсделок ${c.n} · WR ${c.winrate}% · БУ ${c.be ?? 0} · avgR ${c.avg_r} · PF ${c.pf} · $ ${usdFmt(c.usd)}` : `${p} · ${s} · ОТКЛЮЧЕНО · нет сделок`;
  return (
    <div data-testid={`heatmap-cell-${id}`} data-off={off ? "1" : "0"} title={tip} onClick={() => c && onCell?.(p, s)}
      className={`group relative font-mono text-xs text-center py-2 ${onCell && c ? "cursor-pointer" : "cursor-default"} hover:brightness-125 transition-[filter] ${c?.low_sample && !off ? "border border-dashed border-amber-400/60 opacity-60" : ""} ${off ? "border border-[#2a2a2a] text-neutral-500" : ""}`}
      style={{ background: off ? OFF_BG : scale(metric, c[metric], maxUsd) }}>
      <span className={off ? "line-through decoration-red-500/70" : ""}>{c ? fmt(metric, c[metric]) : "выкл"}</span>
      {c && <span className="absolute right-1 bottom-0 text-[8px] text-white/60">{c.n}</span>}
      {onToggle && <Toggle id={id} off={off} onClick={() => onToggle([`${p}|${s}`], !off)} />}
    </div>
  );
};

const Toolbar = ({ red, offKeys, basis, busy, run }) => {
  const loss = red.reduce((a, x) => a + x.usd, 0);
  const btn = "flex items-center gap-2 h-8 px-3 text-xs rounded-sm border transition-colors duration-150 disabled:opacity-40 disabled:cursor-not-allowed";
  return (
    <div className="flex flex-wrap items-center gap-2 mb-3" data-testid="heatmap-toolbar">
      <button data-testid="heatmap-disable-red" disabled={busy || !red.length} onClick={() => run(red.map((x) => x.key), true)}
        className={`${btn} border-red-500/60 text-red-200 hover:bg-red-500/15`}>
        <Ban className="w-3.5 h-3.5" />Отключить красные · <span className="font-mono" data-testid="heatmap-red-count">{red.length}</span>
        {red.length > 0 && <span className="font-mono text-red-400">{usdFmt(loss)} $</span>}
      </button>
      <button data-testid="heatmap-enable-all" disabled={busy || !offKeys.length} onClick={() => run(offKeys, false)}
        className={`${btn} border-[#262626] text-neutral-300 hover:border-emerald-500 hover:text-emerald-300`}>
        <RotateCcw className="w-3.5 h-3.5" />Включить всё · <span className="font-mono" data-testid="heatmap-off-count">{offKeys.length}</span>
      </button>
      {basis && <span className="text-[11px] text-neutral-500" data-testid="heatmap-usd-basis">
        $ — фиксированный риск {basis.risk_usd.toLocaleString("ru-RU")} $ на сделку (депозит {basis.deposit.toLocaleString("ru-RU")} из «Как в автоторговле» × {basis.risk_pct}%). Отключённые связки не торгуются: автоторговля, Telegram, бэктест.
      </span>}
    </div>
  );
};

export const Heatmap = ({ matrix, pairs, onSelect, selected, onCell, blocked = [], onToggle, basis }) => {
  const [metric, setMetric] = useState("usd");
  const [busy, setBusy] = useState(false);
  const offSet = new Set(blocked);
  const rows = pairs.filter((p) => matrix[p] || STRATEGIES.some((s) => offSet.has(`${p}|${s}`)));
  const cells = rows.flatMap((p) => STRATEGIES.map((s) => ({ key: `${p}|${s}`, c: matrix[p]?.[s] })));
  const red = cells.filter((x) => x.c && !offSet.has(x.key) && x.c.usd < 0).map((x) => ({ key: x.key, usd: x.c.usd }));
  const offKeys = cells.filter((x) => offSet.has(x.key)).map((x) => x.key);
  const maxUsd = Math.max(0, ...cells.filter((x) => x.c && !offSet.has(x.key)).map((x) => Math.abs(x.c.usd || 0)));
  const run = async (keys, off) => {
    setBusy(true);
    if (off) setMetric("usd");
    try { await onToggle(keys, off); } finally { setBusy(false); }
  };
  return (
    <div>
      {onToggle && <Toolbar red={red} offKeys={offKeys} basis={basis} busy={busy} run={run} />}
      <div className="flex flex-wrap gap-1 mb-4" data-testid="heatmap-metric-tabs">
        {METRICS.map(([k, l]) => (
          <button key={k} data-testid={`heatmap-metric-${k}`} onClick={() => setMetric(k)}
            className={`px-3 py-1.5 text-xs border-b-2 transition-colors duration-150 ${metric === k ? "border-[#3b82f6] text-white" : "border-transparent text-neutral-500 hover:text-white"}`}>{l}</button>
        ))}
        <span className="ml-auto text-[11px] text-neutral-500 self-center flex items-center gap-2"><span className="w-3 h-3 border border-dashed border-amber-400 inline-block" /> &lt; 30 сделок — не вывод</span>
      </div>
      {!rows.length ? <div className="text-sm text-neutral-500" data-testid="heatmap-empty">Нет закрытых сделок</div> : (
        <div className="overflow-x-auto scroll-thin">
          <div className="grid gap-[2px] min-w-[560px]" style={{ gridTemplateColumns: `90px repeat(${STRATEGIES.length}, minmax(80px,1fr))` }} data-testid="heatmap-grid">
            <div />
            {STRATEGIES.map((s) => <div key={s} className="font-mono text-[11px] text-neutral-400 text-center py-1">{s}</div>)}
            {rows.map((p) => (
              <div key={p} className="contents">
                <button data-testid={`heatmap-row-${p}`} onClick={() => onSelect(p)}
                  className={`font-mono text-xs text-left px-2 py-2 hover:text-white transition-colors ${selected === p ? "text-[#3b82f6]" : "text-neutral-300"}`}>{p}</button>
                {STRATEGIES.map((s) => (
                  <Cell key={s} p={p} s={s} c={matrix[p]?.[s]} off={offSet.has(`${p}|${s}`)} metric={metric} maxUsd={maxUsd} onCell={onCell} onToggle={onToggle && ((k, o) => run(k, o))} />
                ))}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
};
