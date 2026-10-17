import { useEffect, useState } from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { api, BACKEND_URL, PHASE_RU } from "@/lib/api";
import { RValue } from "@/components/Primitives";
import { Sheet, SheetContent, SheetHeader, SheetTitle } from "@/components/ui/sheet";

const fp = (p) => (p == null ? "—" : Number(Number(p).toPrecision(6)));
const dt = (t) => (t ? new Date(t * 1000).toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", year: "2-digit", hour: "2-digit", minute: "2-digit" }) : "—");
const TR = { open: "в позиции", tp: "тейк", sl: "стоп", timeout: "по времени", no_target: "нет цели ≥1.5R", no_stop: "нет стопа" };

const Row = ({ k, v, testId }) => (
  <div className="flex justify-between gap-4 py-1 border-b border-[#1a1a1a] text-sm">
    <span className="text-neutral-500">{k}</span><span data-testid={testId} className="font-mono text-right">{v}</span>
  </div>
);

const Block = ({ title, children, testId }) => (
  <div className="bg-[#111111] border border-[#262626] p-4" data-testid={testId}>
    <div className="text-[11px] uppercase tracking-[0.15em] text-neutral-500 mb-2">{title}</div>{children}
  </div>
);

const Analysis = ({ ev }) => {
  const a = ev.analysis;
  if (!a) return null;
  return (
    <Block title="Самоанализ сделки" testId="bo-card-analysis">
      <div data-testid="bo-card-tag" className="text-sm text-[#c084fc] mb-2">{ev.tag_label || a.tag}</div>
      <Row k="MAE (макс. против)" v={`${a.mae}R`} testId="bo-card-mae" />
      <Row k="MFE (макс. в пользу)" v={`${a.mfe}R`} testId="bo-card-mfe" />
      {a.post != null && ["early_tp", "clean_win", "stop_hunt"].includes(a.tag) && <Row k="Ход за уровень тейка после выхода" v={`${a.post}R`} />}
      <Row k="Длительность" v={`${a.bars} свечей H4`} />
      <div className="text-[11px] text-neutral-500 mt-3 mb-1">Если бы:</div>
      {Object.entries(ev.cf_labels).map(([k, l]) => <Row key={k} k={l} v={<RValue r={a.cf?.[k]} />} testId={`bo-card-cf-${k}`} />)}
    </Block>
  );
};

const VERD = { сильный: "text-emerald-300 border-emerald-500/50", средний: "text-amber-200 border-amber-500/50", слабый: "text-red-300 border-red-500/50" };
const EntryNote = ({ n }) => (
  <Block title={`Анализ входа ${n.direction}`} testId="bo-card-entry-note">
    <div className="mb-2"><span data-testid="bo-card-verdict" className={`font-mono text-[11px] uppercase px-2 py-0.5 border ${VERD[n.verdict]}`}>вход {n.verdict}</span></div>
    <ul className="space-y-1 text-sm text-neutral-300">{n.lines.map((l, i) => <li key={i}>{l}</li>)}</ul>
    <ul className="mt-2 space-y-0.5 text-sm">
      {n.pros.map((p, i) => <li key={`p${i}`} className="text-emerald-400">+ {p}</li>)}
      {n.cons.map((c, i) => <li key={`c${i}`} className="text-red-400">− {c}</li>)}
    </ul>
  </Block>
);

export const BreakoutCard = ({ id, onClose, onPrev, onNext }) => {
  const [ev, setEv] = useState(null);
  useEffect(() => { setEv(null); if (id) api.get(`/breakouts/item/${encodeURIComponent(id)}`).then((r) => setEv(r.data)); }, [id]);
  const tr = ev?.trade;
  const nav = "h-8 w-8 grid place-items-center border border-[#262626] hover:border-neutral-500 disabled:opacity-30";
  return (
    <Sheet open={!!id} onOpenChange={(o) => !o && onClose()}>
      <SheetContent side="right" className="w-full sm:max-w-[920px] bg-[#0a0a0a] border-[#262626] overflow-y-auto scroll-thin" data-testid="bo-card">
        <SheetHeader className="text-left">
          <div className="flex items-center gap-2 pr-8">
            <button data-testid="bo-card-prev" disabled={!onPrev} onClick={onPrev} className={nav}><ChevronLeft className="w-4 h-4" /></button>
            <button data-testid="bo-card-next" disabled={!onNext} onClick={onNext} className={nav}><ChevronRight className="w-4 h-4" /></button>
            <SheetTitle className="ml-2" data-testid="bo-card-title">{ev ? `${ev.name} · пробой W фрактала ${ev.side === "up" ? "↑" : "↓"} · ${dt(ev.bar_t)}` : "Загрузка…"}</SheetTitle>
          </div>
        </SheetHeader>
        {ev && (
          <div className="space-y-4 mt-4">
            <img alt="chart" data-testid="bo-card-chart" className="w-full border border-[#262626]"
              src={`${BACKEND_URL}/api/breakouts/${encodeURIComponent(ev.id)}/chart.png?stage=${ev.fvg ? "fvg" : "break"}`} />
            {ev.entry_note && <EntryNote n={ev.entry_note} />}
            {ev.excluded.length > 0 && <div data-testid="bo-card-excluded" className="text-xs border-l-2 border-amber-500/60 pl-3 text-amber-200">Не входит в текущую статистику: {ev.excluded.join(", ")}</div>}
            <div className="grid md:grid-cols-2 gap-4">
              <Block title="Пробой" testId="bo-card-break">
                <Row k="Уровень фрактала" v={fp(ev.level)} />
                <Row k="Свеча H4" v={`${dt(ev.bar_t)} · close ${fp(ev.bar.c)}`} />
                <Row k="Фаза" v={`${PHASE_RU[ev.phase.phase] || ev.phase.phase}${ev.phase.bias === "up" ? " ↑" : ev.phase.bias === "down" ? " ↓" : ""}`} testId="bo-card-phase" />
                <Row k="Сценарий" v={`${ev.kind === "continuation" ? "Продолжение" : "Ложный пробой"} ${ev.arrow}`} testId="bo-card-scenario" />
                <Row k="Цель сценария" v={ev.target ? `${ev.target.label} ${fp(ev.target.price)}` : "—"} />
                <Row k="Сценарий по факту" v={{ hit: "✓ сработал", fail: "✗ не сработал", none: "без движения" }[ev.scen?.result] || "в процессе"} testId="bo-card-scen-result" />
                <Row k="Первый H4 FVG" v={ev.fvg ? `${ev.fvg.dir === "bull" ? "бычий" : "медвежий"} ${fp(ev.fvg.bottom)}–${fp(ev.fvg.top)} · ${ev.agree ? "по сценарию" : "против"}` : "нет"} />
              </Block>
              <Block title="Сделка" testId="bo-card-trade">
                {!tr ? <div className="text-sm text-neutral-500">{ev.status === "watching" ? "Сделки пока нет — жду первый H4 FVG после пробоя" : "Сделки нет — H4 FVG после пробоя не появился"}</div> : <>
                  <Row k="Статус" v={TR[tr.status] || tr.status} testId="bo-card-status" />
                  {tr.rr && <>
                    <Row k="Направление" v={tr.direction.toUpperCase()} />
                    <Row k="Вход" v={`${fp(tr.entry)} · ${dt(tr.entry_t)}`} />
                    <Row k="Стоп" v={`${fp(tr.sl)} · ${tr.sl_label}`} />
                    <Row k="Тейк" v={`${fp(tr.tp)} · ${tr.tp_label}`} />
                    <Row k="R:R" v={`1:${tr.rr}`} />
                    <Row k="Выход" v={dt(tr.exit_t)} />
                    <Row k="Результат" v={<RValue r={tr.result_r} />} testId="bo-card-result" />
                  </>}
                  <Row k="Ваше решение" v={ev.user === "entered" ? "вошёл" : ev.user === "skipped" ? "пропустил" : "—"} testId="bo-card-user" />
                </>}
              </Block>
            </div>
            <Analysis ev={ev} />
          </div>
        )}
      </SheetContent>
    </Sheet>
  );
};
