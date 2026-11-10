export const Panel = ({ title, right, children, className = "", testId }) => (
  <section data-testid={testId} className={`bg-[#111111] border border-[#262626] fade-up ${className}`}>
    {title && (
      <div className="flex items-center justify-between px-4 py-3 border-b border-[#262626]">
        <h3 className="font-display text-xs font-bold uppercase tracking-[0.15em] text-neutral-400">{title}</h3>
        {right}
      </div>
    )}
    <div className="p-4">{children}</div>
  </section>
);

export const Metric = ({ label, value, sub, tone = "text-white", testId, onClick }) => (
  <div data-testid={testId} onClick={onClick} role={onClick ? "button" : undefined}
    className={`bg-[#111111] border border-[#262626] p-4 fade-up hover:border-neutral-600 transition-colors duration-200 ${onClick ? "cursor-pointer active:scale-[0.99]" : ""}`}>
    <div className="text-[11px] uppercase tracking-[0.15em] text-neutral-500 mb-2">{label}</div>
    <div className={`font-mono text-2xl font-bold ${tone}`}>{value}</div>
    {sub && <div className="text-xs text-neutral-500 mt-1 font-mono">{sub}</div>}
  </div>
);

const STATUS_STYLE = {
  pending: "text-blue-300 border-blue-500/40 bg-blue-500/10",
  open: "text-emerald-300 border-emerald-500/40 bg-emerald-500/10",
  closed: "text-neutral-300 border-neutral-600 bg-neutral-800/40",
  cancelled: "text-neutral-500 border-neutral-700",
  skipped_risk: "text-amber-300 border-amber-500/40 bg-amber-500/10",
  skipped_vision: "text-sky-300 border-sky-500/40 bg-sky-500/10",
  paused: "text-red-300 border-red-500/40 bg-red-500/10",
  rejected_phase: "text-purple-300 border-purple-500/40 bg-purple-500/10",
  data_error: "text-red-300 border-red-500/40 bg-red-500/10",
};

export const StatusBadge = ({ status, label, testId }) => (
  <span data-testid={testId} className={`inline-block font-mono text-[10px] uppercase tracking-wider px-1.5 py-0.5 border rounded-sm ${STATUS_STYLE[status] || "text-neutral-400 border-neutral-700"}`}>
    {label}
  </span>
);

export const RValue = ({ r }) => (
  <span className={`font-mono ${r == null ? "text-neutral-500" : r > 0 ? "text-emerald-400" : r < 0 ? "text-red-400" : "text-neutral-300"}`}>
    {r == null ? "—" : `${r > 0 ? "+" : ""}${Number(r).toFixed(2)}R`}
  </span>
);

export const LowSample = ({ n, min = 30 }) => n < min ? (
  <span className="font-mono text-[10px] text-amber-400 border border-amber-500/30 px-1 ml-2">мало данных · {n}/{min}</span>
) : null;
