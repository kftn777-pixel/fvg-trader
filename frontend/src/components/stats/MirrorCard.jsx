import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { Panel } from "@/components/Primitives";
import { VsEquity } from "@/components/stats/VsEquity";

export const MirrorCard = ({ onOpen }) => {
  const [d, setD] = useState(null);
  useEffect(() => { api.get("/vstrat").then((r) => setD(r.data)).catch(() => {}); }, []);
  const r = d?.result;
  if (!r?.strategies) return null;
  const [base, mirror] = r.strategies;
  return (
    <Panel title={`Зеркальная стратегия со стопом · ${mirror.name.replace("Зеркальная · ", "")}`} testId="mirror-card"
      right={<button data-testid="mirror-card-open" onClick={onOpen} className="text-xs text-sky-300 hover:text-white">все тестовые стратегии →</button>}>
      <div className="font-mono text-[11px] text-neutral-500 mb-2" data-testid="mirror-card-summary">
        виртуальный расчёт, без ордеров · основная {base.return_pct > 0 ? "+" : ""}{base.return_pct}% · зеркальная <span className={mirror.return_pct >= 0 ? "text-emerald-400" : "text-red-400"}>{mirror.return_pct > 0 ? "+" : ""}{mirror.return_pct}%</span> · просадка {mirror.max_dd_pct}%
      </div>
      <VsEquity strategies={[base, mirror]} deposit={r.deposit} height={220} testId="mirror-card-equity" />
    </Panel>
  );
};
