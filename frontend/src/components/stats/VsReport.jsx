import { useEffect, useState } from "react";
import { api, errMsg } from "@/lib/api";
import { Panel, Metric } from "@/components/Primitives";
import { Heatmap } from "@/components/Heatmap";
import { StatTiles, EquityGrid, Slices } from "@/components/stats/Report";
import { VS_COLORS } from "@/components/stats/VsEquity";

const usd = (v) => `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toLocaleString("ru-RU", { maximumFractionDigits: 0 })} $`;

export const VsReport = ({ strategies, at }) => {
  const [i, setI] = useState(1);
  const [s, setS] = useState(null);
  const [err, setErr] = useState("");
  const [pair, setPair] = useState("");
  useEffect(() => {
    setS(null); setErr(""); setPair("");
    api.get(`/vstrat/report/${i}`).then((r) => setS(r.data)).catch((e) => setErr(errMsg(e)));
  }, [i, at]);
  const fixedSum = s ? Object.values(s.matrix).flatMap((row) => Object.values(row)).reduce((a, c) => a + (c.usd || 0), 0) : 0;
  const grow = !!(s?.compound && s.usd_growth != null);
  const sum = grow ? s.usd_growth : fixedSum;
  return (
    <div className="space-y-4" data-testid="vs-report">
      <div className="flex flex-wrap items-center gap-3">
        <span className="text-[11px] uppercase tracking-[0.15em] text-neutral-500">Отчёт по тестовой стратегии</span>
        <div className="flex border border-[#262626]" data-testid="vs-report-tabs">
          {strategies.slice(1).map((x, k) => (
            <button key={x.name} data-testid={`vs-report-tab-${k + 1}`} onClick={() => setI(k + 1)} title={x.name}
              className={`px-4 h-9 text-sm transition-colors duration-150 ${i === k + 1 ? "bg-white text-black" : "text-neutral-400 hover:text-white"}`}>
              <span className="inline-block w-2 h-2 mr-2 rounded-full" style={{ background: VS_COLORS[k + 1] }} />{k ? "Лучший стоп" : "Общий стоп"}
            </button>
          ))}
        </div>
        <span className="text-xs text-neutral-500 truncate max-w-xl" data-testid="vs-report-name">{strategies[i]?.name}</span>
      </div>
      {err && <div className="text-sm text-amber-300" data-testid="vs-report-empty">{err}</div>}
      {s && (
        <>
          <StatTiles tot={s.total} p="vs-stat" last={<Metric testId="vs-stat-usd" label="Итог $" value={usd(sum)} sub={grow ? `с ростом баланса от ${Number(s.deposit).toLocaleString("ru-RU")} $` : `риск ${s.usd_basis?.risk_usd} $ на сделку`} tone={sum >= 0 ? "text-emerald-400" : "text-red-400"} />} />
          <Panel title="Тепловая карта · пара × стратегия · тестовая" testId="vs-heatmap-panel">
            <Heatmap matrix={s.matrix} pairs={s.pairs.filter((p) => Object.keys(s.matrix[p] || {}).some((k) => k !== "BO"))} onSelect={(p) => setPair(p === pair ? "" : p)} selected={pair} />
            <p className="text-[11px] text-neutral-600 mt-3">Только просмотр: клетки тестовой стратегии не отключаются и на основную не влияют. Пробои W в карте не показаны — они есть в срезе «По стратегии».</p>
          </Panel>
          <EquityGrid s={s} pair={pair} p="vs-equity" />
          <Slices s={s} p="vs-slice" />
        </>
      )}
    </div>
  );
};
