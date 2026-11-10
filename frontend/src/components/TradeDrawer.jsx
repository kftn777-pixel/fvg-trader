import { useEffect, useState } from "react";
import { Check, X, RefreshCw } from "lucide-react";
import { toast } from "sonner";
import { Sheet, SheetContent, SheetHeader, SheetTitle, SheetDescription } from "@/components/ui/sheet";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { api, errMsg, BACKEND_URL, STRATEGY_NAMES, STATUS_RU, PHASE_RU, fmtPrice, fmtDate } from "@/lib/api";
import { StatusBadge, RValue } from "@/components/Primitives";
import { MarketChart } from "@/components/MarketChart";
import { CloseReview } from "@/components/journal/CloseReview";
import { ExplainButton } from "@/components/explain/TradeExplain";
import { FullImage } from "@/components/FullImage";
import { PosCardFor } from "@/components/poscard/PosCardFor";

const Row = ({ k, v, testId }) => (
  <div className="flex justify-between py-1.5 border-b border-[#1a1a1a] text-sm">
    <span className="text-neutral-500">{k}</span><span data-testid={testId} className="font-mono">{v}</span>
  </div>
);

const TAG_RU = {
  stop_hunt: "Стоп сняли — затем цена дошла до тейка", be_cut: "Выбило в БУ — без БУ был бы плюс",
  near_miss: "Почти дошла до тейка, потом стоп", early_tp: "После тейка цена прошла ещё ≥1R",
  instant_loss: "Сразу против", plain_loss: "Обычный стоп", be_saved: "БУ спас от убытка", clean_win: "Чистая прибыль", other: "Прочее",
};
const CF_RU = { actual: "Факт", fixed2: "Фикс 2R", fixed3: "Фикс 3R", fractal: "W фрактал", no_be: "Без БУ" };

const TradeAnalysis = ({ a }) => (
  <div className="bg-[#111111] border border-[#262626] p-4" data-testid="trade-self-analysis">
    <div className="text-[11px] uppercase tracking-[0.15em] text-neutral-500 mb-3">Самоанализ</div>
    <div data-testid="trade-analysis-tag" className="text-sm text-[#c084fc] mb-2">{TAG_RU[a.tag] || a.tag}</div>
    <Row k="MAE (макс. против)" v={`${a.mae}R`} testId="trade-analysis-mae" />
    <Row k="MFE (макс. в пользу)" v={`${a.mfe}R`} testId="trade-analysis-mfe" />
    {a.post_mfe != null && <Row k="Ход после выхода" v={`${a.post_mfe}R`} />}
    <div className="text-[11px] text-neutral-500 mt-3 mb-1">Если бы цель была:</div>
    {Object.entries(CF_RU).map(([k, l]) => <Row key={k} k={l} v={<RValue r={a.cf?.[k]} />} testId={`trade-analysis-cf-${k}`} />)}
  </div>
);

const BotVsMe = ({ t, onSaved }) => {
  const [r, setR] = useState(t.user_result_r ?? "");
  const save = async (decision) => {
    try {
      const res = await api.patch(`/trades/${t.id}/decision`, { user_decision: decision, user_result_r: r === "" ? null : Number(r) });
      onSaved(res.data);
      toast.success("Решение сохранено");
    } catch (e) { toast.error(errMsg(e)); }
  };
  const btn = (val, label) => (
    <button data-testid={`decision-${val}`} onClick={() => save(val)}
      className={`flex-1 h-9 text-sm border rounded-sm transition-colors duration-150 ${t.user_decision === val ? "bg-[#3b82f6] border-[#3b82f6] text-white" : "border-[#262626] hover:border-neutral-500"}`}>{label}</button>
  );
  return (
    <div className="bg-[#0a0a0a] border border-[#262626] p-4" data-testid="bot-vs-me">
      <div className="text-[11px] uppercase tracking-[0.15em] text-neutral-500 mb-3">Бот против меня</div>
      <div className="flex gap-2 mb-3">{btn("took", "Я взял")}{btn("skipped", "Я пропустил")}</div>
      <div className="flex items-center gap-2">
        <input data-testid="user-result-input" value={r} onChange={(e) => setR(e.target.value)} placeholder="мой результат, R"
          className="flex-1 h-9 bg-[#111111] border border-[#262626] px-3 font-mono text-sm outline-none focus:border-[#3b82f6]" />
        <button data-testid="user-result-save" onClick={() => save(t.user_decision || "took")} className="h-9 px-3 border border-[#262626] text-sm hover:border-neutral-500">Сохранить</button>
      </div>
      <div className="flex justify-between mt-3 text-sm"><span className="text-neutral-500">Бот</span><RValue r={t.result_r} /></div>
      <div className="flex justify-between text-sm"><span className="text-neutral-500">Я</span>
        <RValue r={t.user_decision === "skipped" ? 0 : (t.user_result_r ?? (t.user_decision ? t.result_r : null))} /></div>
    </div>
  );
};

const Details = ({ t }) => (
  <div>
    <Row k="Направление" v={t.direction.toUpperCase()} testId="trade-direction" />
    <Row k="Тип ордера" v={t.order_type === "market" ? "по рынку" : "лимит"} />
    <Row k="Вход" v={fmtPrice(t.entry, t.symbol)} testId="trade-entry" />
    <Row k="Стоп" v={fmtPrice(t.sl, t.symbol)} testId="trade-sl" />
    <Row k="Тейк" v={fmtPrice(t.tp, t.symbol)} testId="trade-tp" />
    <Row k="R:R" v={`1:${Number(t.rr).toFixed(2)}`} testId="trade-rr" />
    <Row k="Риск" v={`${t.risk_pct}%`} />
    <Row k="Фаза" v={`${PHASE_RU[t.phase] || t.phase}${t.phase_bias === "up" ? " ↑" : t.phase_bias === "down" ? " ↓" : ""}`} />
    <Row k="Цель" v={`${t.target_type === "fractal" ? "W фрактал" : "фикс. R"}${t.tight ? " · цель близко" : ""}`} />
    <Row k="Безубыток" v={t.be ? "да" : "нет"} />
    <Row k="Результат" v={<RValue r={t.result_r} />} testId="trade-result" />
    <Row k="Графики в TG" v={t.charts_status} testId="trade-charts-status" />
    {t.skip_reason && <div className="text-xs text-amber-400 mt-2" data-testid="trade-skip-reason">{t.skip_reason}</div>}
    {t.cancel_reason && <div className="text-xs text-neutral-400 mt-2">Отмена: {t.cancel_reason}</div>}
  </div>
);

export const TradeDrawer = ({ tradeId, onClose, onChange }) => {
  const [t, setT] = useState(null);
  const [img, setImg] = useState(null);
  useEffect(() => { setT(null); if (tradeId) api.get(`/trades/${tradeId}`).then((r) => setT(r.data)); }, [tradeId]);
  const saved = (nt) => { setT(nt); onChange?.(); };
  const resend = async () => {
    try { const r = await api.post(`/trades/${t.id}/resend`); setT(r.data); toast(`Графики: ${r.data.charts_status}`); } catch (e) { toast.error(errMsg(e)); }
  };
  const hasChart = t && t.source !== "backtest" && t.setup_bar;
  return (
    <Sheet open={!!tradeId} onOpenChange={(o) => !o && onClose()}>
      <SheetContent side="right" data-testid="trade-drawer" className="w-full sm:w-[80vw] sm:max-w-none bg-[#0a0a0a] border-l border-[#262626] overflow-y-auto scroll-thin">
        {!t ? (
          <div>
            <SheetTitle className="sr-only">Сделка</SheetTitle>
            <SheetDescription className="sr-only">Загрузка сделки</SheetDescription>
            <div className="font-mono text-xs text-neutral-500 animate-pulse">загрузка…</div>
          </div>
        ) : (
          <>
            <SheetHeader className="mb-4">
              <SheetTitle className="font-display font-black tracking-tight text-2xl flex items-center gap-3">
                {t.symbol} <span className="text-neutral-500 font-normal text-base">{STRATEGY_NAMES[t.strategy]}</span>
                <StatusBadge status={t.status} label={STATUS_RU[t.status]} testId="drawer-status" />
              </SheetTitle>
              <SheetDescription className="font-mono text-xs">{fmtDate(t.setup_time)} · источник: {t.source}</SheetDescription>
              <div className="pt-2"><ExplainButton kind="main" id={t.id} testId="drawer-explain-button" /></div>
            </SheetHeader>
            <div className="grid grid-cols-1 xl:grid-cols-[1fr_340px] gap-4">
              <div className="space-y-4 min-w-0">
                {hasChart ? (
                  <Tabs defaultValue="live">
                    <TabsList className="bg-transparent border-b border-[#262626] rounded-none w-full justify-start p-0 h-auto">
                      {[["live", "Интерактивный H4"], ["w", "Интерактивный W1"], ["tg", "Картинки Telegram"]].map(([v, l]) => (
                        <TabsTrigger key={v} value={v} data-testid={`drawer-tab-${v}`} className="rounded-none border-b-2 border-transparent data-[state=active]:border-[#3b82f6] data-[state=active]:bg-transparent px-4 py-2">{l}</TabsTrigger>
                      ))}
                    </TabsList>
                    <TabsContent value="live"><MarketChart symbol={t.symbol} tf="H4" trade={t} height={460} testId="drawer-chart-h4" /></TabsContent>
                    <TabsContent value="w"><MarketChart symbol={t.symbol} tf="W" height={460} testId="drawer-chart-w" /></TabsContent>
                    <TabsContent value="tg" className="space-y-3">
                      {[["h4", "H4"], ["w1", "W1"]].map(([k, l]) => (
                        <img key={k} data-testid={`tg-image-${k}`} alt={l} title="Открыть на весь экран" onClick={() => setImg(k)} className="w-full border border-[#262626] cursor-zoom-in" src={`${BACKEND_URL}/api/trades/${t.id}/chart/${k}`} />
                      ))}
                      {img && <FullImage testId="tg-image-full" src={`${BACKEND_URL}/api/trades/${t.id}/chart/${img}`} title={`${t.symbol} · ${img.toUpperCase()}`} onClose={() => setImg(null)} />}
                      <button data-testid="resend-charts-button" onClick={resend} className="flex items-center gap-2 text-sm border border-[#262626] px-3 h-9 hover:border-neutral-500"><RefreshCw className="w-4 h-4" />Переотправить альбом в Telegram</button>
                    </TabsContent>
                  </Tabs>
                ) : <div className="text-sm text-neutral-500 border border-[#262626] p-6">Сделка из бэктеста / демо-истории — график не строится.</div>}
                <div className="bg-[#111111] border border-[#262626] p-4">
                  <div className="text-[11px] uppercase tracking-[0.15em] text-neutral-500 mb-3">События</div>
                  <div className="space-y-1">{(t.events || []).map((e, i) => (
                    <div key={i} className="flex gap-4 font-mono text-xs"><span className="text-neutral-500 w-36">{fmtDate(e.time)}</span><span>{e.event}</span>{e.price != null && <span className="text-neutral-400">{fmtPrice(e.price, t.symbol)}</span>}</div>
                  ))}</div>
                </div>
              </div>
              <div className="space-y-4">
                {["open", "pending"].includes(t.status) && <PosCardFor source="main" refId={t.id} testId="drawer-poscard" />}
                <div className="bg-[#111111] border border-[#262626] p-4"><Details t={t} /></div>
                <CloseReview t={t} />
                {Object.keys(t.checklist || {}).length > 0 && (
                  <div className="bg-[#111111] border border-[#262626] p-4" data-testid="trade-checklist">
                    <div className="text-[11px] uppercase tracking-[0.15em] text-neutral-500 mb-3">Чек-лист условий</div>
                    {Object.entries(t.checklist).map(([k, v]) => (
                      <div key={k} className="flex items-center gap-2 text-sm py-1">
                        {v ? <Check className="w-4 h-4 text-emerald-400" /> : <X className="w-4 h-4 text-red-400" />}<span className={v ? "" : "text-neutral-500"}>{k}</span>
                      </div>
                    ))}
                  </div>
                )}
                {t.analysis && <TradeAnalysis a={t.analysis} />}
                <BotVsMe t={t} onSaved={saved} />
              </div>
            </div>
          </>
        )}
      </SheetContent>
    </Sheet>
  );
};
