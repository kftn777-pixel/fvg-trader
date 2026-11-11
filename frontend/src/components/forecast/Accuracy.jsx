import { Panel } from "@/components/Primitives";

const pc = (v) => (v == null ? "—" : `${v}%`);
const tone = (v) => (v == null ? "text-neutral-500" : v >= 55 ? "text-emerald-400" : v >= 48 ? "text-amber-300" : "text-red-400");
const r = (v) => `${v > 0 ? "+" : ""}${v}R`;

const Big = ({ label, v, n, testId }) => (
  <div data-testid={testId}>
    <div className="text-[10px] uppercase tracking-[0.15em] text-neutral-500">{label}</div>
    <div className={`font-mono text-3xl font-bold ${tone(v)}`}>{pc(v)}</div>
    <div className="text-[11px] text-neutral-500 font-mono">{n ? `по ${n} проверкам` : "ещё не проверено"}</div>
  </div>
);

const Mini = ({ title, rows, cols, testId }) => (
  <div data-testid={testId}>
    <div className="text-xs text-neutral-400 mb-1">{title}</div>
    {rows.length ? (
      <table className="w-full text-xs font-mono"><tbody>
        {rows.map((x) => <tr key={x[cols[0]]} className="border-b border-[#1a1a1a]">{cols.map((c, i) => <td key={c} className={`py-1 ${i ? "text-right" : ""} ${c === "dir" ? tone(x.dir) : "text-neutral-300"}`}>{c === "dir" || c === "range" ? pc(x[c]) : x[c]}</td>)}</tr>)}
      </tbody></table>) : <div className="text-[11px] text-neutral-600">пока нет данных</div>}
  </div>
);

/** «Точность прогнозов»: every stored forecast is checked after its period — direction, range, trades with / against the forecast. */
export const Accuracy = ({ rep, horizon }) => {
  const x = rep?.[horizon];
  if (!x) return null;
  return (
    <Panel title={`Точность прогнозов на ${horizon === "day" ? "день" : "неделю"} · ${x.n_forecasts} прогнозов`} testId="forecast-accuracy">
      <div className="grid grid-cols-2 md:grid-cols-4 gap-6">
        <Big label="Направление" v={x.dir} n={x.dir_n} testId="forecast-acc-dir" />
        <Big label="Диапазон (±30%)" v={x.range} n={x.range_n} testId="forecast-acc-range" />
        <div data-testid="forecast-acc-trades">
          <div className="text-[10px] uppercase tracking-[0.15em] text-neutral-500">Сделки по прогнозу / против</div>
          <div className="font-mono text-xl font-bold"><span className={x.with_r >= 0 ? "text-emerald-400" : "text-red-400"}>{r(x.with_r)}</span> <span className="text-neutral-600">/</span> <span className={x.against_r >= 0 ? "text-emerald-400" : "text-red-400"}>{r(x.against_r)}</span></div>
          <div className="text-[11px] text-neutral-500">реальные закрытые сделки за период прогноза</div>
        </div>
        <Mini title="Калибровка: обещал → сбылось" rows={x.calibration} cols={["bucket", "dir", "n"]} testId="forecast-acc-cal" />
      </div>
      <div className="grid md:grid-cols-3 gap-6 mt-6">
        <Mini title="По парам" rows={x.by_pair.slice(0, 12)} cols={["symbol", "dir", "range", "dir_n"]} testId="forecast-acc-pairs" />
        <Mini title="По предикторам" rows={x.by_predictor} cols={["name", "dir", "n"]} testId="forecast-acc-pred" />
        <Mini title="Последние проверки" rows={x.last.map((l) => ({ ...l, dir: l.dir_n ? Math.round((100 * l.dir_hits) / l.dir_n) : null }))} cols={["date", "dir", "dir_n"]} testId="forecast-acc-last" />
      </div>
    </Panel>
  );
};
