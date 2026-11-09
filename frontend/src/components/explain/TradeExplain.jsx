import { useEffect, useState } from "react";
import { FileText } from "lucide-react";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { api, errMsg } from "@/lib/api";
import { ExplainChart } from "@/components/explain/ExplainChart";

const TONE = { exit: "border-l-emerald-500/60", why: "border-l-amber-500/60", stop: "border-l-red-500/60", take: "border-l-emerald-500/40", entry: "border-l-blue-500/60" };

const Section = ({ s }) => (
  <div data-testid={`explain-sec-${s.key}`} className={`bg-[#111111] border border-[#262626] border-l-2 ${TONE[s.key] || "border-l-neutral-600"} p-4`}>
    <div className="text-[11px] uppercase tracking-[0.15em] text-neutral-400 mb-2">{s.title}</div>
    <ul className="space-y-1">{s.items.filter(Boolean).map((x, i) => <li key={i} className="text-sm text-neutral-200 leading-relaxed">{x}</li>)}</ul>
  </div>
);

export const TradeExplain = ({ kind, id, onClose }) => {
  const [d, setD] = useState(null);
  const [err, setErr] = useState(null);
  useEffect(() => {
    setD(null); setErr(null);
    if (id) api.get(`/explain/trade/${kind}/${encodeURIComponent(id)}`).then((r) => setD(r.data)).catch((e) => setErr(errMsg(e)));
  }, [kind, id]);
  return (
    <Sheet open={!!id} onOpenChange={(o) => !o && onClose()}>
      <SheetContent side="right" data-testid="explain-sheet" className="w-full sm:w-[78vw] sm:max-w-none bg-[#0a0a0a] border-l border-[#262626] overflow-y-auto scroll-thin">
        <SheetHeader className="mb-4">
          <SheetTitle className="font-display font-black text-2xl" data-testid="explain-title">{d?.title || "Описание сделки"}</SheetTitle>
          <SheetDescription className="text-sm" data-testid="explain-summary">{d ? d.summary : err || "загрузка…"}</SheetDescription>
        </SheetHeader>
        {d && (
          <div className="space-y-4">
            {d.chart ? <ExplainChart chart={d.chart} testId="explain-chart" /> : <div className="text-sm text-neutral-500 border border-[#262626] p-4">{d.no_chart}</div>}
            <div className="flex flex-wrap gap-3 text-[11px] font-mono text-neutral-500" data-testid="explain-legend">
              <span><b className="text-blue-400">—</b> вход</span><span><b className="text-red-400">—</b> стоп</span><span><b className="text-emerald-400">—</b> тейк</span>
              <span><b className="text-amber-400">- -</b> FVG / части «По графику»</span><span><b className="text-purple-400">- -</b> W фрактал</span><span><b className="text-neutral-400">- -</b> диапазон</span>
            </div>
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">{d.sections.map((s) => <Section key={s.key} s={s} />)}</div>
          </div>
        )}
      </SheetContent>
    </Sheet>
  );
};

export const ExplainButton = ({ kind, id, testId = "explain-button", label = "Подробное описание входа и выхода" }) => {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button data-testid={testId} onClick={(e) => { e.stopPropagation(); setOpen(true); }}
        className="inline-flex items-center gap-2 h-9 px-3 text-sm border border-amber-500/50 text-amber-200 hover:bg-amber-500/10 transition-colors duration-150">
        <FileText className="w-4 h-4" />{label}
      </button>
      {open && <TradeExplain kind={kind} id={id} onClose={() => setOpen(false)} />}
    </>
  );
};
