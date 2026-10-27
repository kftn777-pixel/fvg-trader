const PAIR_MODE = { block: "блокировать", reverse: "разворот", skip: "пропуск" };
const item = (x) => String(x).replace("|", " · ");

export const fmtVal = (k, v) => {
  if (v === true) return "вкл";
  if (v === false) return "выкл";
  if (v === null || v === undefined || v === "") return "—";
  if (k?.endsWith("pair_mode")) return PAIR_MODE[v] || v;
  return typeof v === "object" ? JSON.stringify(v) : String(v);
};

const Chips = ({ items, tone, sign, testId }) => {
  if (!items.length) return null;
  const shown = items.slice(0, 14);
  return (
    <div className="flex flex-wrap gap-1 mt-1" data-testid={testId}>
      {shown.map((x) => <span key={x} className={`font-mono text-[10px] px-1.5 py-0.5 border ${tone}`}>{sign}{item(x)}</span>)}
      {items.length > shown.length && <span className="text-[10px] text-neutral-500 self-center">ещё {items.length - shown.length}</span>}
    </div>
  );
};

const Row = ({ r, testId }) => (
  <li data-testid={testId} className="py-1.5 border-t border-[#1a1a1a] first:border-t-0">
    <div className="flex items-baseline justify-between gap-3 text-xs">
      <span className="text-neutral-300">{r.label}</span>
      {r.list ? (
        <span className="font-mono text-[11px] text-neutral-500 shrink-0">{r.from_n} → {r.to_n}</span>
      ) : (
        <span className="font-mono text-[11px] shrink-0"><span className="text-neutral-500">{fmtVal(r.key, r.from)}</span><span className="text-neutral-600 mx-1.5">→</span><span className="text-white">{fmtVal(r.key, r.to)}</span></span>
      )}
    </div>
    {r.list && <>
      <Chips items={r.added} sign="+" tone="border-emerald-500/40 text-emerald-300" testId={`${testId}-added`} />
      <Chips items={r.removed} sign="−" tone="border-red-500/40 text-red-300" testId={`${testId}-removed`} />
    </>}
  </li>
);

export const DiffList = ({ rows, limit, testId, empty = "Без изменений" }) => {
  if (!rows?.length) return <div className="text-xs text-neutral-500" data-testid={`${testId}-empty`}>{empty}</div>;
  const shown = limit ? rows.slice(0, limit) : rows;
  return (
    <div>
      <ul data-testid={testId}>{shown.map((r) => <Row key={r.key} r={r} testId={`${testId}-${r.key}`} />)}</ul>
      {shown.length < rows.length && <div className="text-[11px] text-neutral-500 mt-1">и ещё {rows.length - shown.length} изменений</div>}
    </div>
  );
};
