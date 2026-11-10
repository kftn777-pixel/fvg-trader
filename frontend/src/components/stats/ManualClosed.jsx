import { Panel, LowSample } from "@/components/Primitives";
import { STRATEGY_NAMES } from "@/lib/api";

const sign = (x) => `${x > 0 ? "+" : ""}${x}R`;

const Block = ({ label, m, testId }) => (
  <div data-testid={testId}>
    <div className="text-xs text-neutral-500 mb-1">{label}{m && <LowSample n={m.n} />}</div>
    <div className={`font-mono text-2xl font-bold ${m?.total_r > 0 ? "text-emerald-400" : m?.n ? "text-red-400" : "text-neutral-500"}`}>{m?.n ? sign(m.total_r) : "—"}</div>
    <div className="font-mono text-xs text-neutral-500">{m?.n ? `N ${m.n} · WR ${m.winrate}% · БУ ${m.be ?? 0} · avg ${m.avg_r} · PF ${m.pf}` : "нет сделок"}</div>
  </div>
);

/** Statistics: trades closed by hand from the terminal — separately; the general totals include both kinds. */
export const ManualClosed = ({ mc }) => {
  if (!mc) return null;
  const rows = Object.entries(mc.by_strategy || {});
  return (
    <Panel title={`Ручные закрытия · ${mc.total.n} сделок`} testId="manual-closed-panel">
      <p className="text-xs text-neutral-500 mb-4">Общая статистика выше учитывает и ручные, и автоматические закрытия. Здесь — только сделки, закрытые вами вручную, для сравнения.</p>
      <div className="grid grid-cols-2 gap-4">
        <Block label="Закрыты вручную" m={mc.total} testId="manual-closed-total" />
        <Block label="Закрыты автоматически (тейк / стоп / правило)" m={mc.auto} testId="manual-closed-auto" />
      </div>
      {rows.length > 0 && (
        <div className="mt-4 flex flex-wrap gap-2" data-testid="manual-closed-by-strategy">
          {rows.map(([k, m]) => (
            <span key={k} data-testid={`manual-closed-strategy-${k}`} className="px-2 h-7 inline-flex items-center gap-2 border border-[#262626] text-xs font-mono text-neutral-300">
              {STRATEGY_NAMES[k] || k}<span className={m.total_r >= 0 ? "text-emerald-400" : "text-red-400"}>{sign(m.total_r)}</span><span className="text-neutral-600">· {m.n}</span>
            </span>
          ))}
        </div>
      )}
    </Panel>
  );
};
