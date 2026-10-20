import { Checkbox } from "@/components/ui/checkbox";

export const fmtSize = (b) => (b >= 1e6 ? `${(b / 1e6).toFixed(1)} МБ` : `${Math.max(1, Math.round((b || 0) / 1e3))} КБ`);
export const fmtTotals = (t) => `+${t.added || 0} новых · ${t.updated || 0} обновлено${t.skipped ? ` · ${t.skipped} пропущено` : ""}`;

const Progress = ({ p, testId }) => {
  if (p.state === "error") return <span data-testid={testId} className="text-xs text-red-300 max-w-[50%] text-right">{p.msg}</span>;
  if (p.state === "done") return <span data-testid={testId} className="font-mono text-xs text-emerald-300">{fmtTotals(p)}</span>;
  const pct = p.pages ? Math.round((p.done / p.pages) * 100) : 0;
  return (
    <span data-testid={testId} className="flex items-center gap-2 font-mono text-xs text-sky-300">
      <span className="w-24 h-1.5 bg-[#1f1f1f] overflow-hidden"><span className="block h-full bg-sky-400 transition-[width] duration-300" style={{ width: `${pct}%` }} /></span>{pct}%
    </span>
  );
};

export const SectionList = ({ items, sel, onToggle, prog = {}, testPrefix, disabled }) => (
  <div className="divide-y divide-[#1a1a1a] border border-[#1f1f1f]" data-testid={`${testPrefix}-sections`}>
    {items.map((s) => (
      <label key={s.key} data-testid={`${testPrefix}-section-${s.key}`} className="flex items-center gap-3 px-3 py-2 text-sm cursor-pointer hover:bg-white/[0.02] transition-colors">
        <Checkbox data-testid={`${testPrefix}-check-${s.key}`} checked={sel.includes(s.key)} disabled={disabled} onCheckedChange={() => onToggle(s.key)} className="border-neutral-500" />
        <span className="flex-1 text-neutral-200">{s.name}</span>
        {s.info && !prog[s.key] && <span className="font-mono text-xs text-neutral-500">{s.info}</span>}
        {prog[s.key] && <Progress p={prog[s.key]} testId={`${testPrefix}-progress-${s.key}`} />}
      </label>
    ))}
  </div>
);

export const toggleIn = (setSel) => (k) => setSel((s) => (s.includes(k) ? s.filter((x) => x !== k) : [...s, k]));
