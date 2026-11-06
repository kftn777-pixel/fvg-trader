import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Zap, Send, Database, Radio } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg, STRATEGIES, STRATEGY_NAMES, STATUS_RU, PHASE_RU, fmtDate, fmtPrice } from "@/lib/api";
import { Panel, Metric, StatusBadge, RValue } from "@/components/Primitives";
import { MarketChart } from "@/components/MarketChart";
import { TradeDrawer } from "@/components/TradeDrawer";
import { OpenPositions } from "@/components/OpenPositions";
import { PendingLimits } from "@/components/PendingLimits";
import { StatusGroups } from "@/components/dashboard/StatusGroups";
import { BreakoutCard } from "@/components/breakouts/BreakoutCard";
import { useAuth } from "@/context/AuthContext";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";

const Exposure = ({ exposure, limit }) => {
  const entries = Object.entries(exposure || {}).sort((a, b) => b[1] - a[1]);
  if (!entries.length) return <div className="text-sm text-neutral-500">Нет открытого риска</div>;
  return (
    <div className="space-y-2">
      {entries.map(([cur, v]) => (
        <div key={cur} data-testid={`exposure-${cur}`} className="flex items-center gap-3">
          <span className="font-mono text-xs w-10">{cur}</span>
          <div className="flex-1 h-2 bg-[#1a1a1a] relative">
            <div className={`h-2 ${v >= limit ? "bg-red-500" : v >= limit * 0.66 ? "bg-amber-500" : "bg-[#3b82f6]"}`} style={{ width: `${Math.min(v / limit, 1) * 100}%` }} />
          </div>
          <span className="font-mono text-xs w-16 text-right">{v}% / {limit}%</span>
        </div>
      ))}
    </div>
  );
};

const Integration = ({ ok, label, hint, icon: Icon, testId }) => (
  <div data-testid={testId} className="flex items-center gap-3 py-2 border-b border-[#1a1a1a] last:border-0">
    <Icon className={`w-4 h-4 ${ok ? "text-emerald-400" : "text-amber-400"}`} />
    <span className="text-sm flex-1">{label}</span>
    <span className={`font-mono text-[11px] ${ok ? "text-emerald-400" : "text-amber-400"}`}>{ok ? "OK" : hint}</span>
  </div>
);

export default function Dashboard() {
  const { user } = useAuth();
  const [ov, setOv] = useState(null);
  const [recent, setRecent] = useState([]);
  const [sym, setSym] = useState("EURUSD");
  const [strat, setStrat] = useState("S1");
  const [pairs, setPairs] = useState(["EURUSD"]);
  const [busy, setBusy] = useState(false);
  const [openId, setOpenId] = useState(null);
  const [boId, setBoId] = useState(null);
  const [grp, setGrp] = useState(null);
  const openRow = (t) => (t.kind === "bo" ? setBoId(t.id) : setOpenId(t.id));

  const load = () => {
    api.get("/overview").then((r) => setOv(r.data));
    api.get("/trades", { params: { limit: 10 } }).then((r) => setRecent(r.data.filter((t) => t.source !== "backtest")));
  };
  useEffect(() => {
    load();
    api.get("/settings").then((r) => setPairs(r.data.pairs));
    window.addEventListener("fvg:refresh", load);
    return () => window.removeEventListener("fvg:refresh", load);
  }, []);

  const demo = async () => {
    setBusy(true);
    try {
      const r = await api.post("/demo/signal", { symbol: sym, strategy: strat });
      toast.success(`Сигнал: ${STATUS_RU[r.data.status] || r.data.status}`);
      load();
    } catch (e) { toast.error(errMsg(e)); }
    setBusy(false);
  };

  const c = ov?.counts || {};
  return (
    <div className="space-y-6">
      <div className="flex items-end justify-between gap-4 flex-wrap">
        <div>
          <h1 className="font-display font-bold tracking-tight text-3xl sm:text-4xl lg:text-5xl">Терминал</h1>
          <p className="text-neutral-500 text-sm mt-2">Сигналы Pine → журнал → графики → Telegram. Только закрытые бары H4.</p>
        </div>
        {ov && (
          <div data-testid="system-status" className={`font-mono text-xs px-3 py-2 border ${ov.paused || (user && !user.active) ? "border-red-500 text-red-400 bg-red-500/10" : "border-emerald-500/40 text-emerald-400 bg-emerald-500/5"}`}>
            {user && !user.active ? "● ОСТАНОВЛЕН — подписка закончилась, только просмотр" : ov.paused ? "● АВАРИЙНАЯ ПАУЗА — новые входы блокируются" : `● АКТИВЕН · ${ov.pairs} пар · ${ov.events_total} событий`}
          </div>
        )}
      </div>

      <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-4">
        <Metric testId="metric-open" label="В позиции" value={c.open || 0} tone="text-emerald-400" onClick={() => setGrp("open")} />
        <Metric testId="metric-pending" label="Лимиты" value={c.pending || 0} tone="text-blue-400" onClick={() => setGrp("pending")} />
        <Metric testId="metric-closed" label="Закрыто" value={c.closed || 0} onClick={() => setGrp("closed")} />
        <Metric testId="metric-cancelled" label="Отменено" value={c.cancelled || 0} tone="text-neutral-400" onClick={() => setGrp("cancelled")} />
        <Metric testId="metric-skipped" label="Пропущено по риску" value={c.skipped_risk || 0} tone="text-amber-400" onClick={() => setGrp("skipped_risk")} />
        <Metric testId="metric-pending-charts" label="Графики в очереди" value={ov?.pending_charts || 0} tone="text-purple-400" onClick={() => setGrp("charts")} />
      </div>
      <StatusGroups status={grp} onClose={() => setGrp(null)} onOpen={(t) => { setGrp(null); openRow(t); }} />

      <div className="grid grid-cols-1 lg:grid-cols-4 gap-4">
        <Panel title="Рынок" className="lg:col-span-3" testId="dashboard-chart-panel"
          right={<Select value={sym} onValueChange={setSym}>
            <SelectTrigger data-testid="dashboard-symbol-select" className="w-32 h-8 font-mono text-xs"><SelectValue /></SelectTrigger>
            <SelectContent className="bg-[#111111]">{pairs.map((p) => <SelectItem key={p} value={p} className="font-mono text-xs">{p}</SelectItem>)}</SelectContent>
          </Select>}>
          <MarketChart symbol={sym} tf="H4" height={440} testId="dashboard-chart" onOpenTrade={setOpenId} />
        </Panel>
        <div className="space-y-4">
          <Panel title="Тестовый сигнал" testId="demo-signal-panel">
            <p className="text-xs text-neutral-500 mb-3">Прогоняет полный путь: риск-лимит → журнал → Telegram (текст + альбом H4/W1).</p>
            <Select value={strat} onValueChange={setStrat}>
              <SelectTrigger data-testid="demo-strategy-select" className="h-9 mb-3 text-xs"><SelectValue /></SelectTrigger>
              <SelectContent className="bg-[#111111]">{STRATEGIES.map((s) => <SelectItem key={s} value={s} className="text-xs">{STRATEGY_NAMES[s]}</SelectItem>)}</SelectContent>
            </Select>
            <button data-testid="demo-signal-button" disabled={busy} onClick={demo}
              className="w-full flex items-center justify-center gap-2 bg-[#3b82f6] hover:bg-blue-500 active:scale-[0.98] text-white text-sm font-medium h-10 rounded-sm transition-[background-color,transform] duration-150 disabled:opacity-50">
              <Zap className="w-4 h-4" />{busy ? "Отправка…" : `Сигнал ${strat} · ${sym}`}
            </button>
          </Panel>
          <Panel title="Риск по валютам" testId="exposure-panel"><Exposure exposure={ov?.exposure} limit={ov?.risk_limit_pct || 3} /></Panel>
          <Panel title="Интеграции" testId="integrations-panel">
            <Integration testId="integration-telegram" icon={Send} ok={ov?.telegram_chat} label="Telegram" hint="нет chat_id" />
            <Integration testId="integration-oanda" icon={Database} ok={ov && (["tradingview", "mt5"].includes(ov.candle_source) || (ov.candle_source === "oanda" && ov.oanda))} label={`Свечи: ${{ tradingview: "TradingView", mt5: "MetaTrader 5", oanda: "OANDA" }[ov?.candle_source] || "Demo"}`} hint="DEMO свечи" />
            <Integration testId="integration-webhook" icon={Radio} ok label="Вебхук TradingView" />
            {!ov?.telegram_chat && <Link to="/settings" data-testid="go-settings-link" className="block text-xs text-[#3b82f6] hover:underline mt-2">Настроить →</Link>}
          </Panel>
        </div>
      </div>

      <OpenPositions testId="dash-open-positions" onOpen={openRow} onChange={load} />
      <PendingLimits testId="dash-pending-limits" onOpen={openRow} onChange={load} />

      <Panel title="Последние сигналы" testId="recent-signals-panel" right={<Link to="/journal" className="text-xs text-[#3b82f6] hover:underline" data-testid="recent-to-journal">Весь журнал →</Link>}>
        {!recent.length && <div className="text-sm text-neutral-500">Пока нет сигналов. Подключите Pine-алерт или отправьте тестовый сигнал.</div>}
        <div className="divide-y divide-[#1a1a1a]">
          {recent.map((t) => (
            <button key={t.id} data-testid={`recent-signal-${t.id}`} onClick={() => openRow(t)}
              className="w-full grid grid-cols-[90px_1fr_90px_110px_110px_80px] items-center gap-3 py-2.5 text-left hover:bg-[#1a1a1a] px-2 transition-colors duration-150">
              <span className="font-mono text-sm font-bold">{t.symbol}</span>
              <span className="text-sm text-neutral-300 truncate">{STRATEGY_NAMES[t.strategy] || "Пробой W"} · <span className={t.direction === "long" ? "text-emerald-400" : "text-red-400"}>{t.direction.toUpperCase()}</span> · {PHASE_RU[t.phase]}</span>
              <span className="font-mono text-xs">{fmtPrice(t.entry, t.symbol)}</span>
              <StatusBadge status={t.status} label={STATUS_RU[t.status]} />
              <span className="font-mono text-xs text-neutral-500">{fmtDate(t.setup_time)}</span>
              <RValue r={t.result_r} />
            </button>
          ))}
        </div>
      </Panel>
      <TradeDrawer tradeId={openId} onClose={() => setOpenId(null)} onChange={load} />
      {boId && <BreakoutCard id={boId} onClose={() => setBoId(null)} />}
    </div>
  );
}
