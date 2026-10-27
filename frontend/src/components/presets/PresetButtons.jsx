import { Check, Zap } from "lucide-react";

export const PresetButtons = ({ items, onApply, busy }) => {
  if (!items.length) return <div className="text-sm text-neutral-500" data-testid="preset-buttons-empty">Пока нет сохранённых наборов — сохраните текущие настройки первым релизом.</div>;
  return (
    <div className="flex flex-wrap gap-2" data-testid="preset-buttons">
      {[...items].reverse().map((p) => (
        <button key={p.id} data-testid={`preset-apply-btn-${p.id}`} disabled={busy} onClick={() => !p.active && onApply(p)}
          title={p.active ? "Эти настройки сейчас действуют" : `Применить сразу · отличий от текущих: ${p.n_vs_current}`}
          className={`group flex items-center gap-2 h-10 px-4 text-sm border rounded-sm transition-colors duration-150 disabled:opacity-50 ${p.active
            ? "border-emerald-500 bg-emerald-500/10 text-emerald-200 cursor-default" : "border-[#262626] text-neutral-200 hover:border-[#3b82f6] hover:bg-[#3b82f6]/10"}`}>
          {p.active ? <Check className="w-4 h-4" /> : <Zap className="w-4 h-4 text-neutral-500 group-hover:text-[#3b82f6]" />}
          <span className="max-w-[240px] truncate">{p.name}</span>
          {!p.active && <span className="font-mono text-[10px] text-neutral-500">Δ{p.n_vs_current}</span>}
        </button>
      ))}
    </div>
  );
};
