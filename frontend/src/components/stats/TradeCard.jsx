import { useEffect, useState } from "react";
import { ChevronLeft, ChevronRight, Maximize2 } from "lucide-react";
import { api, BACKEND_URL, PHASE_RU, fmtDate } from "@/lib/api";
import { RValue } from "@/components/Primitives";
import { Row, Block, EntryNote } from "@/components/breakouts/BreakoutCard";
import { FullImage } from "@/components/FullImage";
import { Sheet, SheetContent, SheetHeader, SheetTitle } from "@/components/ui/sheet";

const fp = (p) => (p == null ? "—" : Number(Number(p).toPrecision(6)));
const OUT = { tp: "тейк", sl: "стоп", be: "безубыток", manual: "вручную", timeout: "по времени" };

const Analysis = ({ t }) => {
  const a = t.analysis;
  if (!a) return null;
  return (
    <Block title="Самоанализ сделки" testId="tr-card-analysis">
      <div data-testid="tr-card-tag" className="text-sm text-[#c084fc] mb-2">{t.tag_label || a.tag}</div>
      <Row k="MAE (макс. против)" v={`${a.mae}R`} testId="tr-card-mae" />
      <Row k="MFE (макс. в пользу)" v={`${a.mfe}R`} testId="tr-card-mfe" />
      {a.post_mfe ? <Row k="Ход после выхода" v={`${a.post_mfe}R`} /> : null}
      <div className="text-[11px] text-neutral-500 mt-3 mb-1">Если бы:</div>
      {Object.entries(t.cf_labels).map(([k, l]) => <Row key={k} k={l} v={<RValue r={a.cf?.[k]} />} testId={`tr-card-cf-${k}`} />)}
    </Block>
  );
};

const title = (t) => `${t.symbol} · ${t.strategy_name} · ${t.direction === "long" ? "LONG" : "SHORT"} · ${fmtDate(t.setup_time)}`;

export const TradeCard = ({ id, onClose, onPrev, onNext }) => {
  const [t, setT] = useState(null);
  const [full, setFull] = useState(false);
  useEffect(() => { setT(null); if (id) api.get(`/trades/${id}/review`).then((r) => setT(r.data)); }, [id]);
  const nav = "h-8 w-8 grid place-items-center border border-[#262626] hover:border-neutral-500 disabled:opacity-30";
  const src = t && `${BACKEND_URL}/api/trades/${t.id}/review.png`;
  return (
    <Sheet open={!!id} onOpenChange={(o) => !o && onClose()}>
      <SheetContent side="right" onPointerDownOutside={(e) => full && e.preventDefault()} onInteractOutside={(e) => full && e.preventDefault()} onEscapeKeyDown={(e) => full && e.preventDefault()}
        className="w-full sm:max-w-[920px] bg-[#0a0a0a] border-[#262626] overflow-y-auto scroll-thin" data-testid="tr-card">
        <SheetHeader className="text-left">
          <div className="flex items-center gap-2 pr-8">
            <button data-testid="tr-card-prev" disabled={!onPrev} onClick={onPrev} className={nav}><ChevronLeft className="w-4 h-4" /></button>
            <button data-testid="tr-card-next" disabled={!onNext} onClick={onNext} className={nav}><ChevronRight className="w-4 h-4" /></button>
            <SheetTitle className="ml-2" data-testid="tr-card-title">{t ? title(t) : "Загрузка…"}</SheetTitle>
          </div>
        </SheetHeader>
        {t && (
          <div className="space-y-4 mt-4">
            {t.chartable ? (
              <div className="relative group">
                <img alt="chart" data-testid="tr-card-chart" onClick={() => setFull(true)} className="w-full border border-[#262626] cursor-zoom-in" src={src} />
                <button data-testid="tr-card-fullscreen" onClick={() => setFull(true)} title="На весь экран"
                  className="absolute top-2 right-2 h-8 px-2 flex items-center gap-1 text-xs bg-black/70 border border-[#333] text-white opacity-80 group-hover:opacity-100 hover:border-neutral-400">
                  <Maximize2 className="w-3.5 h-3.5" /><span className="hidden sm:inline">На весь экран</span>
                </button>
              </div>
            ) : <div data-testid="tr-card-no-chart" className="text-sm text-neutral-500 border border-[#262626] p-4">Для этой сделки нет графика (демо или импорт CSV без свечи сетапа).</div>}
            {full && <FullImage testId="tr-full" src={`${src}?hd=true`} title={<>{title(t)} · <RValue r={t.result_r} /></>} onClose={() => setFull(false)} onPrev={onPrev} onNext={onNext} />}
            <EntryNote n={t.entry_note} />
            <div className="grid md:grid-cols-2 gap-4">
              <Block title="Сделка" testId="tr-card-trade">
                <Row k="Стратегия" v={t.strategy_name} />
                <Row k="Источник" v={{ live: "форвард", backtest: "бэктест", demo: "демо" }[t.source] || t.source} />
                <Row k="Ордер" v={t.order_type === "market" ? "по рынку" : "лимит"} />
                <Row k="Вход" v={fp(t.entry)} />
                <Row k="Стоп" v={`${fp(t.sl_initial || t.sl)}${t.sl_initial && t.sl_initial !== t.sl ? ` → ${fp(t.sl)}` : ""}`} />
                <Row k="Тейк" v={`${fp(t.tp)} · ${t.target_type === "fractal" ? "W фрактал" : "фикс. R"}`} />
                <Row k="R:R" v={`1:${Math.round((t.rr || 0) * 100) / 100}`} />
              </Block>
              <Block title="Итог" testId="tr-card-result-block">
                <Row k="Сетап" v={fmtDate(t.setup_time)} />
                <Row k="Закрыта" v={fmtDate(t.closed_time)} />
                <Row k="Выход" v={`${OUT[t.outcome] || t.outcome || "—"}${t.exit_price != null ? ` · ${fp(t.exit_price)}` : ""}`} testId="tr-card-outcome" />
                <Row k="Фаза" v={`${PHASE_RU[t.phase] || t.phase || "—"}${t.phase_bias === "up" ? " ↑" : t.phase_bias === "down" ? " ↓" : ""}`} />
                <Row k="Результат" v={<RValue r={t.result_r} />} testId="tr-card-result" />
              </Block>
            </div>
            <Analysis t={t} />
          </div>
        )}
      </SheetContent>
    </Sheet>
  );
};
