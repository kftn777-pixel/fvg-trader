import { useEffect, useState } from "react";
import { ChevronLeft, ChevronRight, Download, Maximize2, X, ZoomIn, ZoomOut } from "lucide-react";
import { createPortal } from "react-dom";
import { api, BACKEND_URL, PHASE_RU } from "@/lib/api";
import { RValue } from "@/components/Primitives";
import { Sheet, SheetContent, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { ExplainButton } from "@/components/explain/TradeExplain";
import { PosCardFor } from "@/components/poscard/PosCardFor";

const fp = (p) => (p == null ? "—" : Number(Number(p).toPrecision(6)));
const dt = (t) => (t ? new Date(t * 1000).toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", year: "2-digit", hour: "2-digit", minute: "2-digit" }) : "—");
const TR = { open: "в позиции", tp: "тейк", sl: "стоп", timeout: "по времени", no_target: "нет цели ≥2R", no_stop: "нет стопа", pending: "лимит ждёт", no_fill: "лимит не исполнен", rule_exit: "закрыта по правилу", dfvg_wait: "ждёт выхода из D FVG", dfvg_cancel: "отменена (D FVG)", dfvg_low_rr: "отменена (R:R<2 после D FVG)", dfvg_expired: "отменена (нет выхода из D FVG)", no_lot: "пропущена: лот меньше минимального у брокера" };

export const Row = ({ k, v, testId }) => (
  <div className="flex justify-between gap-4 py-1 border-b border-[#1a1a1a] text-sm">
    <span className="text-neutral-500">{k}</span><span data-testid={testId} className="font-mono text-right">{v}</span>
  </div>
);

export const Block = ({ title, children, testId }) => (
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

const FullChart = ({ ev, onClose, onPrev, onNext }) => {
  const [zoom, setZoom] = useState(false);
  const [reps, setReps] = useState([]);
  const [rid, setRid] = useState("");
  const [m, setM] = useState(null);
  useEffect(() => { api.get("/mt5/reports").then((r) => setReps(r.data.filter((x) => x.app_symbol === ev.symbol))); }, [ev.symbol]);
  useEffect(() => { setM(null); if (rid) api.get(`/breakouts/item/${encodeURIComponent(ev.id)}/mt5`, { params: { rid } }).then((r) => setM(r.data)); }, [rid, ev.id]);
  useEffect(() => {
    const k = (e) => {
      if (e.key === "Escape") { e.stopPropagation(); e.preventDefault(); onClose(); }
      if (e.key === "ArrowLeft" && onPrev) { e.preventDefault(); onPrev(); }
      if (e.key === "ArrowRight" && onNext) { e.preventDefault(); onNext(); }
    };
    window.addEventListener("keydown", k, true);
    return () => window.removeEventListener("keydown", k, true);
  }, [onClose, onPrev, onNext]);
  const q = `stage=${ev.fvg ? "fvg" : "break"}&hd=true${rid ? `&mt5=${rid}` : ""}`;
  const src = `${BACKEND_URL}/api/breakouts/${encodeURIComponent(ev.id)}/chart.png?${q}`;
  const b = "h-9 min-w-9 px-2 flex items-center justify-center gap-1 bg-[#111] border border-[#333] hover:border-neutral-400 text-white text-xs disabled:opacity-30";
  return createPortal(
    <div data-testid="bo-chart-fullscreen" className="fixed inset-0 z-[1000] bg-black flex flex-col pointer-events-auto" onClick={(e) => e.stopPropagation()}>
      <div className="flex items-center gap-2 px-4 h-12 border-b border-[#222] shrink-0">
        <button data-testid="bo-full-prev" disabled={!onPrev} onClick={onPrev} className={b} title="Предыдущая сделка (←)"><ChevronLeft className="w-4 h-4" /></button>
        <button data-testid="bo-full-next" disabled={!onNext} onClick={onNext} className={b} title="Следующая сделка (→)"><ChevronRight className="w-4 h-4" /></button>
        <span data-testid="bo-full-title" className="text-sm text-neutral-300 truncate ml-2">{ev.name} · пробой W фрактала {ev.side === "up" ? "↑" : "↓"} · {dt(ev.bar_t)}
          {ev.trade?.result_r != null && <> · приложение <RValue r={ev.trade.result_r} /></>}</span>
        {m && <span data-testid="bo-full-mt5-info" className="text-xs text-[#f97316] ml-2 truncate">{m.found ? `MT5 ${m.direction?.toUpperCase()} ${m.r != null ? `${m.r > 0 ? "+" : ""}${m.r}R` : ""} · сдвиг ${m.offset_h} ч` : "в отчёте MT5 нет совпадающей сделки"}</span>}
        <div className="ml-auto flex gap-2 items-center">
          {reps.length > 0 && (
            <select data-testid="bo-full-mt5-select" value={rid} onChange={(e) => setRid(e.target.value)} className="h-9 bg-[#111] border border-[#333] px-2 text-xs text-white">
              <option value="">Без MT5</option>{reps.map((r) => <option key={r.id} value={r.id}>MT5: {r.name}</option>)}
            </select>
          )}
          <a data-testid="bo-full-download" href={`${src}&download=true`} download className={b} title="Скачать PNG"><Download className="w-4 h-4" />PNG</a>
          <button data-testid="bo-chart-zoom" onClick={() => setZoom((z) => !z)} className={b} title={zoom ? "Вписать в экран" : "Увеличить 1:1"}>{zoom ? <ZoomOut className="w-4 h-4" /> : <ZoomIn className="w-4 h-4" />}</button>
          <button data-testid="bo-chart-close" onClick={onClose} className={b} title="Закрыть (Esc)"><X className="w-4 h-4" /></button>
        </div>
      </div>
      <div className={`flex-1 min-h-0 ${zoom ? "overflow-auto" : "overflow-hidden flex items-center justify-center"} p-2`}>
        <img alt="chart" data-testid="bo-chart-fullscreen-img" src={src} onClick={() => setZoom((z) => !z)}
          className={zoom ? "max-w-none cursor-zoom-out" : "max-w-full max-h-full object-contain cursor-zoom-in"} />
      </div>
    </div>,
    document.body,
  );
};

const VERD = { сильный: "text-emerald-300 border-emerald-500/50", средний: "text-amber-200 border-amber-500/50", слабый: "text-red-300 border-red-500/50" };
export const EntryNote = ({ n }) => (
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
  const [full, setFull] = useState(false);
  useEffect(() => { setEv(null); if (id) api.get(`/breakouts/item/${encodeURIComponent(id)}`).then((r) => setEv(r.data)); }, [id]);
  const tr = ev?.trade;
  const nav = "h-8 w-8 grid place-items-center border border-[#262626] hover:border-neutral-500 disabled:opacity-30";
  return (
    <Sheet open={!!id} onOpenChange={(o) => !o && onClose()}>
      <SheetContent side="right" onPointerDownOutside={(e) => full && e.preventDefault()} onInteractOutside={(e) => full && e.preventDefault()} onEscapeKeyDown={(e) => full && e.preventDefault()}
        className="w-full sm:max-w-[920px] bg-[#0a0a0a] border-[#262626] overflow-y-auto scroll-thin" data-testid="bo-card">
        <SheetHeader className="text-left">
          <div className="flex items-center gap-2 pr-8">
            <button data-testid="bo-card-prev" disabled={!onPrev} onClick={onPrev} className={nav}><ChevronLeft className="w-4 h-4" /></button>
            <button data-testid="bo-card-next" disabled={!onNext} onClick={onNext} className={nav}><ChevronRight className="w-4 h-4" /></button>
            <SheetTitle className="ml-2" data-testid="bo-card-title">{ev ? `${ev.name} · пробой W фрактала ${ev.side === "up" ? "↑" : "↓"} · ${dt(ev.bar_t)}` : "Загрузка…"}</SheetTitle>
          </div>
        </SheetHeader>
        {ev && (
          <div className="space-y-4 mt-4">
            {ev.trade?.entry != null && <ExplainButton kind="bo" id={ev.id} testId="bo-card-explain-button" />}
            {["open", "pending"].includes(ev.trade?.status) && <PosCardFor source="bo" refId={ev.id} testId="bo-poscard" />}
            <div className="relative group">
              <img alt="chart" data-testid="bo-card-chart" onClick={() => setFull(true)} className="w-full border border-[#262626] cursor-zoom-in"
                src={`${BACKEND_URL}/api/breakouts/${encodeURIComponent(ev.id)}/chart.png?stage=${ev.fvg ? "fvg" : "break"}`} />
              <button data-testid="bo-card-fullscreen" onClick={() => setFull(true)} title="На весь экран"
                className="absolute top-2 right-2 h-8 px-2 flex items-center gap-1 text-xs bg-black/70 border border-[#333] text-white opacity-80 group-hover:opacity-100 hover:border-neutral-400">
                <Maximize2 className="w-3.5 h-3.5" />На весь экран
              </button>
            </div>
            {full && <FullChart ev={ev} onClose={() => setFull(false)} onPrev={onPrev} onNext={onNext} />}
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
                {ev.vision && <Row k="Фото-модель" v={`${ev.vision.p >= 0.5 ? "↑ рост" : "↓ падение"} (p↑=${ev.vision.p}) · ${ev.vision.agree ? "✓ совпадает со сделкой" : "✗ против сделки"}${ev.vision.oos ? "" : " · на обучающей части"}`} testId="bo-card-vision" />}
                {ev.fvg && <Row k="FVG за уровнем пробоя" v={ev.beyond ? "✓ целиком за уровнем" : "✗ нет"} testId="bo-card-beyond" />}
              </Block>
              <Block title={tr?.rule ? "Сделка 1 (по 1-му FVG) · итог с правилом" : "Сделка"} testId="bo-card-trade">
                {!tr ? <div className="text-sm text-neutral-500">{ev.status === "watching" ? "Сделки пока нет — жду первый H4 FVG после пробоя" : "Сделки нет — H4 FVG после пробоя не появился"}</div> : <>
                  <Row k="Статус" v={TR[tr.status] || tr.status} testId="bo-card-status" />
                  {tr.rr && <>
                    <Row k="Направление" v={tr.direction.toUpperCase()} />
                    <Row k="Вход" v={`${fp(tr.entry)} · ${tr.entry_t ? dt(tr.entry_t) : "лимит не исполнен"}${tr.mode && tr.mode !== "market" ? " · лимит" : ""}`} />
                    <Row k="Стоп" v={`${fp(tr.sl)} · ${tr.sl_label}`} />
                    <Row k="Тейк" v={`${fp(tr.tp)} · ${tr.tp_label}`} />
                    <Row k="R:R" v={`1:${tr.rr}`} />
                    <Row k="Выход" v={dt(tr.exit_t)} />
                    {tr.dfvg && <>
                      <Row k="Правило D FVG" v={`зона ${fp(tr.dfvg.zone.bottom)}–${fp(tr.dfvg.zone.top)} · заход ${tr.dfvg.touched_t ? dt(tr.dfvg.touched_t) : "нет"}${tr.dfvg.exit_t ? ` · выход ${dt(tr.dfvg.exit_t)}` : ""}${tr.dfvg.why ? ` · ${tr.dfvg.why}` : ""}`} testId="bo-card-dfvg" />
                      <Row k="Исходный сигнал" v={`вход ${fp(tr.dfvg.signal_entry)} · SL ${fp(tr.dfvg.signal_sl)} · ${dt(tr.dfvg.signal_t)}`} />
                      {ev.base && <Row k="Без правила было бы" v={<RValue r={ev.base.result_r} />} testId="bo-card-dfvg-base" />}
                    </>}
                    {tr.rule && <>
                      <Row k="Правило 2-го FVG" v={`${tr.rule.label} → ${tr.rule.action === "switch" ? (tr.rule.features?.same ? "перезаход" : "переворот") : "выход"}`} testId="bo-card-rule" />
                      <Row k="Выход по правилу" v={`${fp(tr.rule.exit_price)} · ${dt(tr.rule.exit_t)} · ${tr.rule.exit_r > 0 ? "+" : ""}${tr.rule.exit_r}R`} />
                      {tr.rule.trade2 && <Row k="Сделка 2" v={`${tr.rule.trade2.direction.toUpperCase()} ${fp(tr.rule.trade2.entry)} · SL ${fp(tr.rule.trade2.sl)} · TP ${fp(tr.rule.trade2.tp)} · ${TR[tr.rule.trade2.status] || tr.rule.trade2.status}${tr.rule.trade2.result_r != null ? ` ${tr.rule.trade2.result_r}R` : ""}`} testId="bo-card-trade2" />}
                      {ev.base && <Row k="Без правила было бы" v={<RValue r={ev.base.result_r} />} />}
                    </>}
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
