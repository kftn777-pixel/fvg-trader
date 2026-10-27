import { useEffect, useState } from "react";
import { toast } from "sonner";
import { api, errMsg } from "@/lib/api";
import { Panel } from "@/components/Primitives";
import { DiffList } from "@/components/presets/DiffList";
import { ReleaseMetrics } from "@/components/presets/ReleaseMetrics";

const Pick = ({ value, onChange, items, testId }) => (
  <select data-testid={testId} value={value} onChange={(e) => onChange(e.target.value)}
    className="h-9 min-w-[220px] bg-[#0a0a0a] border border-[#262626] px-2 text-sm focus:outline-none focus:border-[#3b82f6]">
    <option value="current">Текущие настройки</option>
    {items.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
  </select>
);

export const ComparePanel = ({ items, a, b, onA, onB, tick }) => {
  const [d, setD] = useState(null);
  useEffect(() => {
    if (a === b) { setD(null); return; }
    api.get("/presets/compare", { params: { a, b } }).then((r) => setD(r.data)).catch((e) => toast.error(errMsg(e)));
  }, [a, b, tick]);
  return (
    <Panel title="Сравнение двух релизов" testId="preset-compare-panel">
      <div className="flex flex-wrap items-center gap-2 mb-4">
        <Pick value={a} onChange={onA} items={items} testId="preset-compare-a" />
        <span className="text-neutral-600 text-sm">→</span>
        <Pick value={b} onChange={onB} items={items} testId="preset-compare-b" />
      </div>
      {a === b ? <div className="text-sm text-neutral-500" data-testid="preset-compare-same">Выберите два разных релиза</div> : d && (
        <div className="space-y-4">
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            {[d.a, d.b].map((x, i) => (
              <div key={i} className="border border-[#1f1f1f] p-3">
                <div className="text-xs text-neutral-400 mb-2">{i ? "Б" : "А"} · <span className="text-white font-semibold">{x.name}</span></div>
                <ReleaseMetrics m={x.metrics} testId={`preset-compare-metrics-${i ? "b" : "a"}`} />
              </div>
            ))}
          </div>
          <div>
            <div className="text-[11px] uppercase tracking-[0.12em] text-neutral-500 mb-1">Настройки: «{d.a.name}» → «{d.b.name}» · отличий {d.diff.length}</div>
            <DiffList rows={d.diff} testId="preset-compare-diff" empty="Настройки совпадают" />
          </div>
        </div>
      )}
    </Panel>
  );
};
