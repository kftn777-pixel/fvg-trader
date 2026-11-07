import { useEffect, useState } from "react";
import { ChevronDown } from "lucide-react";
import { api, errMsg, STRATEGY_NAMES, PHASE_RU, fmtDate, fmtPrice, stratLabel } from "@/lib/api";
import { Sheet, SheetContent, SheetHeader, SheetTitle, SheetDescription } from "@/components/ui/sheet";
import { RValue } from "@/components/Primitives";
import { COLORS } from "@/components/self/TagDrillParts";

const TITLE = { open: "В позиции", pending: "Лимиты", closed: "Закрыто", cancelled: "Отменено", skipped_risk: "Пропущено по риску", charts: "Графики в очереди" };
const PAGE = 40;

const Row = ({ t, onOpen }) => (
  <button data-testid={`grp-trade-${t.id}`} onClick={() => onOpen(t)}
    className="w-full grid grid-cols-[86px_1fr_100px_128px_128px_110px_64px] items-center gap-2 py-2 px-2 text-left hover:bg-[#1a1a1a] transition-colors duration-150 text-xs">
    <span className="font-mono font-bold text-sm">{t.symbol.split(":").pop()}</span>
    <span className="text-neutral-300 truncate">{STRATEGY_NAMES[t.strategy] || t.strategy} · <span className={t.direction === "long" ? "text-emerald-400" : "text-red-400"}>{t.direction === "long" ? "LONG" : "SHORT"}</span>{t.phase ? ` · ${PHASE_RU[t.phase] || t.phase}` : ""}</span>
    <span className="font-mono">{fmtPrice(t.entry, t.symbol)}</span>
    <span className="font-mono text-red-300/80">SL {fmtPrice(t.sl, t.symbol)}</span>
    <span className="font-mono text-emerald-300/80">TP {fmtPrice(t.tp, t.symbol)}</span>
    <span className="font-mono text-neutral-500">{fmtDate(t.setup_time)}</span>
    <span className="text-right"><RValue r={t.result_r} /></span>
  </button>
);

const Group = ({ g, onOpen, first }) => {
  const [open, setOpen] = useState(first);
  const [n, setN] = useState(PAGE);
  return (
    <div data-testid={`grp-${g.key}`} className="border border-[#262626] bg-[#0a0a0a]">
      <button data-testid={`grp-${g.key}-toggle`} onClick={() => setOpen(!open)} className="w-full flex flex-wrap items-center gap-3 px-4 py-3 text-left hover:bg-[#141414] transition-colors duration-150">
        <ChevronDown className={`w-4 h-4 text-neutral-500 transition-transform duration-200 ${open ? "" : "-rotate-90"}`} />
        <span className="font-semibold">{g.name}</span>
        <span className="font-mono text-xs text-neutral-400">{g.n} · {g.pct}%</span>
        {g.total_r != null && <RValue r={g.total_r} />}
        <span className="flex flex-wrap gap-1.5 ml-auto">
          {g.strategies.map((s) => (
            <span key={s.key} className="font-mono text-[11px] border px-1.5 py-0.5" style={{ borderColor: `${COLORS[s.key] || "#64748b"}80`, color: COLORS[s.key] || "#94a3b8" }}>
              {stratLabel(s.key)} {s.n}{g.total_r != null ? ` · ${s.total_r > 0 ? "+" : ""}${s.total_r}R` : ""}
            </span>
          ))}
        </span>
      </button>
      {open && (
        <div className="divide-y divide-[#1a1a1a] border-t border-[#1a1a1a]">
          {g.trades.slice(0, n).map((t) => <Row key={t.id} t={t} onOpen={onOpen} />)}
          {g.trades.length > n && <button data-testid={`grp-${g.key}-more`} onClick={() => setN(n + PAGE * 5)} className="w-full py-2 text-xs font-mono text-[#3b82f6] hover:bg-[#141414]">ещё {g.trades.length - n}</button>}
        </div>
      )}
    </div>
  );
};

export const StatusGroups = ({ status, onClose, onOpen }) => {
  const [d, setD] = useState(null);
  const [err, setErr] = useState(null);
  useEffect(() => {
    if (!status) return;
    setD(null); setErr(null);
    api.get("/trade-groups", { params: { status } }).then((r) => setD(r.data)).catch((e) => setErr(errMsg(e)));
  }, [status]);
  return (
    <Sheet open={!!status} onOpenChange={(o) => !o && onClose()}>
      <SheetContent side="right" className="w-full sm:max-w-4xl bg-[#0d0d0d] border-[#262626] overflow-y-auto scroll-thin" data-testid="status-groups">
        <SheetHeader>
          <SheetTitle className="font-display text-xl" data-testid="status-groups-title">{TITLE[status]}{d ? ` · ${d.total}` : ""}</SheetTitle>
          <SheetDescription className="text-xs text-neutral-500">По группам инструментов и стратегиям{d && d.shown < d.total ? ` · показаны последние ${d.shown}` : ""}</SheetDescription>
        </SheetHeader>
        <div className="space-y-3 mt-4">
          {err && <p className="text-sm text-red-400">{err}</p>}
          {!d && !err && <div className="font-mono text-xs text-neutral-500 animate-pulse">загрузка…</div>}
          {d && !d.groups.length && <p data-testid="status-groups-empty" className="text-sm text-neutral-500">Сделок нет.</p>}
          {d?.groups.map((g, i) => <Group key={g.key} g={g} onOpen={onOpen} first={i === 0 || d.total <= 30} />)}
        </div>
      </SheetContent>
    </Sheet>
  );
};
