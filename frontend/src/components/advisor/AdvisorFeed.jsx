import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import { RunCard } from "@/components/advisor/RunCard";

const KINDS = [["", "Все"], ["paid", "ИИ"], ["free", "Бесплатный"]];

export const AdvisorFeed = ({ tick }) => {
  const [kind, setKind] = useState("");
  const [rows, setRows] = useState(null);
  const [more, setMore] = useState(false);
  const load = useCallback(async (before) => {
    const r = (await api.get("/advisor/runs", { params: { limit: 10, ...(kind ? { kind } : {}), ...(before ? { before } : {}) } })).data;
    setRows((p) => (before ? [...(p || []), ...r] : r));
    setMore(r.length === 10);
  }, [kind]);
  useEffect(() => { load(); }, [load, tick]);
  return (
    <div className="space-y-4" data-testid="advisor-feed">
      <div className="flex items-center gap-1">
        {KINDS.map(([k, t]) => (
          <button key={k || "all"} data-testid={`advisor-feed-${k || "all"}`} onClick={() => setKind(k)}
            className={`h-8 px-3 text-xs font-mono border transition-colors duration-200 ${kind === k ? "border-[#3b82f6] text-white bg-[#3b82f6]/10" : "border-[#262626] text-neutral-400 hover:text-white"}`}>{t}</button>
        ))}
      </div>
      {rows === null && <div className="font-mono text-xs text-neutral-500 animate-pulse">загрузка…</div>}
      {rows && !rows.length && <p data-testid="advisor-feed-empty" className="text-sm text-neutral-500 border border-dashed border-[#262626] p-6">Сводок пока нет. Они появятся в начале часа (в :15), когда советник включён и в MT5 есть открытые сделки.</p>}
      {rows?.map((r) => <RunCard key={r.id} r={r} />)}
      {more && <button data-testid="advisor-feed-more" onClick={() => load(rows[rows.length - 1].at)} className="h-9 px-4 text-xs font-mono border border-[#262626] hover:border-neutral-500">Показать ещё</button>}
    </div>
  );
};
