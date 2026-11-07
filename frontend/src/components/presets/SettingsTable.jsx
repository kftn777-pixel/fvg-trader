import { Fragment, useEffect, useState } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import { api, errMsg } from "@/lib/api";
import { fmtVal } from "@/components/presets/DiffList";

const cell = (r, side) => {
  if (side === "rel" && !r.saved) return <span className="text-neutral-600 italic">не сохранено</span>;
  if (!r.list) return fmtVal(r.key, r[side]);
  const n = side === "rel" ? r.n_rel : r.n_cur;
  return <span title={(r[side] || []).join(", ")}>{n} шт.</span>;
};

const Changes = ({ r }) => (r.list && r.diff ? (
  <div className="flex flex-wrap gap-1 mt-0.5">
    {r.added.slice(0, 6).map((x) => <span key={`a${x}`} className="text-[9px] font-mono text-emerald-300 border border-emerald-500/30 px-1">+{String(x).replace("|", " · ")}</span>)}
    {r.removed.slice(0, 6).map((x) => <span key={`r${x}`} className="text-[9px] font-mono text-red-300 border border-red-500/30 px-1">−{String(x).replace("|", " · ")}</span>)}
    {r.added.length + r.removed.length > 12 && <span className="text-[9px] text-neutral-500">ещё {r.added.length + r.removed.length - 12}</span>}
  </div>) : null);

const Row = ({ r }) => (
  <tr data-testid={`preset-table-row-${r.key}`} className={`border-b border-[#1a1a1a] align-top transition-colors duration-150 ${r.diff ? "bg-amber-500/[0.06]" : "hover:bg-[#141414]"}`}>
    <td className="px-2 py-1.5 text-xs text-neutral-200 min-w-[200px]">{r.label}{r.diff && <span className="ml-1.5 text-[9px] uppercase tracking-wider text-amber-300">≠</span>}</td>
    <td className="px-2 py-1.5 font-mono text-[11px] text-neutral-400 whitespace-nowrap" data-testid={`preset-table-rel-${r.key}`}>{cell(r, "rel")}</td>
    <td className={`px-2 py-1.5 font-mono text-[11px] whitespace-nowrap ${r.diff ? "text-amber-200 font-semibold" : "text-white"}`} data-testid={`preset-table-cur-${r.key}`}>{cell(r, "cur")}<Changes r={r} /></td>
    <td className="px-2 py-1.5 text-[11px] text-neutral-400 min-w-[220px]">{r.hint ? <><span className="text-neutral-500">{r.hint.up}:</span> {r.hint.r}</> : "—"}</td>
    <td className="px-2 py-1.5 text-[11px] text-neutral-400 min-w-[180px]">{r.hint?.usd || "—"}</td>
  </tr>
);

const Section = ({ s, onlyDiff }) => {
  const [open, setOpen] = useState(true);
  const rows = onlyDiff ? s.rows.filter((r) => r.diff) : s.rows;
  if (!rows.length) return null;
  return (
    <Fragment>
      <tr className="bg-[#0d0d0d] border-y border-[#262626] cursor-pointer" onClick={() => setOpen(!open)} data-testid={`preset-table-section-${s.key}`}>
        <td colSpan={5} className="px-2 py-2 text-[11px] uppercase tracking-[0.14em] text-neutral-300 font-semibold">
          <span className="inline-flex items-center gap-1.5">{open ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronRight className="w-3.5 h-3.5" />}{s.name}
            <span className="font-mono normal-case tracking-normal text-neutral-500">· {s.rows.length}</span>
            {s.n_diff > 0 && <span className="font-mono normal-case tracking-normal text-amber-300">· отличий {s.n_diff}</span>}</span>
        </td>
      </tr>
      {open && rows.map((r) => <Row key={r.key} r={r} />)}
    </Fragment>
  );
};

export const useLiveTable = (pid, open) => {
  const [d, setD] = useState(null);
  const [err, setErr] = useState(null);
  useEffect(() => {
    if (!open || !pid) return undefined;
    setD(null); setErr(null);
    const load = () => api.get(`/presets/${pid}/table`).then((r) => { setD(r.data); setErr(null); }).catch((e) => setErr(errMsg(e)));
    load();
    const id = setInterval(load, 5000);
    return () => clearInterval(id);
  }, [pid, open]);
  return [d, err];
};

export const SettingsTable = ({ d, onlyDiff }) => (
  <div className="overflow-x-auto scroll-thin">
    <table className="w-full text-sm" data-testid="preset-table">
      <thead><tr className="text-left text-[10px] uppercase tracking-[0.12em] text-neutral-500 border-b border-[#262626]">
        {["Параметр", "В релизе", "Сейчас действует", "Если повысить / включить → R", "→ $"].map((h) => <th key={h} className="px-2 py-2 font-medium whitespace-nowrap">{h}</th>)}
      </tr></thead>
      <tbody>{d.sections.map((s) => <Section key={s.key} s={s} onlyDiff={onlyDiff} />)}</tbody>
    </table>
  </div>
);
