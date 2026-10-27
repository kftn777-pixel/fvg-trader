import { fmtDate } from "@/lib/api";

const tone = (v) => (v > 0 ? "text-emerald-400" : v < 0 ? "text-red-400" : "text-neutral-300");
const sg = (v, u = "") => (v == null ? "—" : `${v > 0 ? "+" : ""}${v}${u}`);

const Cell = ({ label, value, cls = "text-white", testId }) => (
  <div data-testid={testId}>
    <div className="text-[10px] uppercase tracking-[0.12em] text-neutral-500">{label}</div>
    <div className={`font-mono text-sm font-semibold ${cls}`}>{value}</div>
  </div>
);

export const ReleaseMetrics = ({ m, testId }) => {
  if (!m) return <div className="text-xs text-neutral-500">нет данных бэктеста</div>;
  const e = m.engine || {};
  const a = m.auto;
  return (
    <div data-testid={testId} className="space-y-2">
      <div className="grid grid-cols-3 sm:grid-cols-6 gap-3">
        <Cell label="Сделок" value={e.n ?? 0} testId={`${testId}-n`} />
        <Cell label="Винрейт" value={`${e.winrate ?? 0}%`} />
        <Cell label="Итог" value={sg(e.total_r, "R")} cls={tone(e.total_r)} testId={`${testId}-total-r`} />
        <Cell label="PF" value={e.pf ?? 0} />
        <Cell label="Просадка" value={`${e.max_dd_r ?? 0}R`} cls="text-amber-300" />
        {a ? <Cell label="Как в автоторг." value={sg(a.return_pct, "%")} cls={tone(a.return_pct)} testId={`${testId}-auto-return`} /> : <Cell label="Как в автоторг." value="—" />}
      </div>
      <div className="font-mono text-[10px] text-neutral-600">
        бэктест от {fmtDate(m.bt_at)}{m.bt_bars ? ` · ${m.bt_bars} свечей H4` : ""}
        {a && <> · депозит {a.deposit} → {a.final} · просадка {a.max_dd_pct}% · взято {a.taken}</>}
      </div>
      {m.stale?.length > 0 && (
        <div data-testid={`${testId}-stale`} className="text-[11px] text-amber-300 border-l-2 border-amber-500/60 pl-2">
          Бэктест считался с другими параметрами: {m.stale.slice(0, 4).join(", ")}{m.stale.length > 4 ? ` и ещё ${m.stale.length - 4}` : ""}. Цифры движка их не учитывают — пересчитайте бэктест и перезапишите релиз.
        </div>
      )}
    </div>
  );
};
