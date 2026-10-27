import { useEffect, useState } from "react";
import { AreaChart, Area, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid } from "recharts";
import { toast } from "sonner";
import { api, errMsg, STRATEGY_NAMES, PHASE_RU } from "@/lib/api";
import { Panel, Metric, LowSample } from "@/components/Primitives";
import { Heatmap } from "@/components/Heatmap";
import { BacktestPanel } from "@/components/BacktestPanel";
import { TradeExplorer } from "@/components/stats/TradeExplorer";
import { PrunePanel } from "@/components/stats/PrunePanel";
import { StopOptPanel } from "@/components/stats/StopOptPanel";
import { VisionPanel } from "@/components/VisionPanel";
import { EtfComparePanel } from "@/components/stats/EtfComparePanel";
import { AtSimPanel } from "@/components/stats/AtSimPanel";
import { Switch } from "@/components/ui/switch";
import { GroupToggles } from "@/components/GroupToggles";
import { VirtualStrategies } from "@/components/stats/VirtualStrategies";
import { MirrorCard } from "@/components/stats/MirrorCard";

const VIEWS = [["main", "Основная стратегия"], ["virtual", "Тестовые стратегии"]];

const SOURCES = [["all", "Все"], ["live", "Форвард"], ["backtest", "Бэктест"], ["demo", "Демо"]];

const Equity = ({ data, testId }) => (
  <div data-testid={testId} className="h-64">
    <ResponsiveContainer width="100%" height="100%">
      <AreaChart data={data.map((d, i) => ({ ...d, i: i + 1 }))} margin={{ left: -10, right: 8, top: 8 }}>
        <CartesianGrid stroke="#1a1a1a" vertical={false} />
        <XAxis dataKey="i" stroke="#525252" fontSize={10} tickLine={false} />
        <YAxis stroke="#525252" fontSize={10} tickLine={false} unit="R" />
        <Tooltip contentStyle={{ background: "#111111", border: "1px solid #262626", fontFamily: "JetBrains Mono", fontSize: 12 }}
          labelFormatter={(i) => `Сделка #${i}`} formatter={(v, n, p) => [`${v}R · ${p.payload.t}`, "Капитал"]} />
        <Area type="monotone" dataKey="equity" stroke="#3b82f6" fill="#3b82f633" strokeWidth={1.5} isAnimationActive={false} />
      </AreaChart>
    </ResponsiveContainer>
  </div>
);

const Slice = ({ title, data, label = (k) => k, testId }) => (
  <Panel title={title} testId={testId}>
    <table className="w-full text-sm">
      <thead><tr className="text-[10px] uppercase tracking-wider text-neutral-500 text-left">
        <th className="pb-2 font-medium">Срез</th><th className="pb-2 font-medium">N</th><th className="pb-2 font-medium">WR</th><th className="pb-2 font-medium">БУ</th><th className="pb-2 font-medium">avg R</th><th className="pb-2 font-medium">PF</th>
      </tr></thead>
      <tbody>{Object.entries(data || {}).map(([k, m]) => (
        <tr key={k} className="border-t border-[#1a1a1a]">
          <td className="py-1.5 text-xs">{label(k)}{m.low_sample && <span className="text-amber-400 ml-1" title="мало данных">*</span>}</td>
          <td className="py-1.5 font-mono text-xs">{m.n}</td>
          <td className="py-1.5 font-mono text-xs">{m.winrate}%</td>
          <td className="py-1.5 font-mono text-xs text-neutral-500">{m.be ?? 0}</td>
          <td className={`py-1.5 font-mono text-xs ${m.avg_r > 0 ? "text-emerald-400" : "text-red-400"}`}>{m.avg_r}</td>
          <td className="py-1.5 font-mono text-xs">{m.pf}</td>
        </tr>
      ))}</tbody>
    </table>
  </Panel>
);

const Compare = ({ title, a, b, la, lb, testId }) => (
  <Panel title={title} testId={testId}>
    <div className="grid grid-cols-2 gap-4">
      {[[la, a], [lb, b]].map(([l, m]) => (
        <div key={l}>
          <div className="text-xs text-neutral-500 mb-1">{l}{m && <LowSample n={m.n} />}</div>
          <div className={`font-mono text-2xl font-bold ${m?.total_r > 0 ? "text-emerald-400" : "text-red-400"}`}>{m ? `${m.total_r > 0 ? "+" : ""}${m.total_r}R` : "—"}</div>
          <div className="font-mono text-xs text-neutral-500">{m ? `N ${m.n} · WR ${m.winrate}% · БУ ${m.be ?? 0} · avg ${m.avg_r} · PF ${m.pf}` : "нет данных"}</div>
        </div>
      ))}
    </div>
  </Panel>
);

const GROUPS = [["", "Все"], ["forex", "Форекс"], ["indices", "Индексы"], ["stocks", "Акции"], ["commodities", "Товары"]];

const GroupTabs = ({ group, onGroup, byGroup }) => (
  <div className="flex flex-wrap gap-2" data-testid="stats-group-tabs">
    {GROUPS.filter(([k]) => !k || byGroup[k]).map(([k, l]) => {
      const m = k ? byGroup[k] : null;
      return (
        <button key={k || "all"} data-testid={`stats-group-${k || "all"}`} onClick={() => onGroup(k)}
          className={`px-3 h-9 text-sm border transition-colors duration-150 ${group === k ? "border-[#3b82f6] bg-[#3b82f6]/10 text-white" : "border-[#262626] text-neutral-400 hover:text-white"}`}>
          {l}{m && <span className={`ml-2 font-mono text-xs ${m.total_r >= 0 ? "text-emerald-400" : "text-red-400"}`}>{m.total_r > 0 ? "+" : ""}{m.total_r}R · {m.n}</span>}
        </button>
      );
    })}
  </div>
);

export default function Statistics() {
  const [source, setSource] = useState("all");
  const [s, setS] = useState(null);
  const [pair, setPair] = useState("");
  const [strat, setStrat] = useState("");
  const [tick, setTick] = useState(0);
  const [group, setGroup] = useState("");
  const [asAuto, setAsAuto] = useState(() => localStorage.getItem("stats_as_auto") !== "0");
  const toggleAuto = (v) => { setAsAuto(v); localStorage.setItem("stats_as_auto", v ? "1" : "0"); };
  const [view, setViewS] = useState(() => localStorage.getItem("stats_view") || "main");
  const setView = (v) => { setViewS(v); localStorage.setItem("stats_view", v); window.scrollTo({ top: 0, behavior: "smooth" }); };
  useEffect(() => { api.get("/stats", { params: { source, group: group || undefined, as_auto: asAuto } }).then((r) => setS(r.data)); }, [source, tick, group, asAuto]);
  const toggleCells = async (keys, off) => {
    try {
      const n = (await api.post("/heatmap/toggle", { keys, off })).data.changed.length;
      toast(n ? `${off ? "Отключено" : "Включено"} связок: ${n}` : "Без изменений");
      setTick((x) => x + 1);
    } catch (e) { toast.error(errMsg(e)); }
  };
  const tot = s?.total;
  return (
    <div className="space-y-6">
      <div className="flex items-end justify-between flex-wrap gap-4">
        <div>
          <h1 className="font-display font-bold tracking-tight text-3xl sm:text-4xl lg:text-5xl">Статистика</h1>
          <p className="text-neutral-500 text-sm mt-2">Пара × стратегия. Результаты с менее чем {s?.min_sample || 30} сделками не являются выводом.</p>
        </div>
        <div className="flex items-center gap-4 flex-wrap">
        <label className="flex items-center gap-2 text-sm text-neutral-300 cursor-pointer" title="Цифры бэктеста — только по сделкам, которые взяла бы автоторговля с вашими текущими правилами">
          <Switch data-testid="stats-as-auto" checked={asAuto} onCheckedChange={toggleAuto} />Как в автоторговле</label>
        <div className="flex border border-[#262626]" data-testid="stats-source-tabs">
          {SOURCES.map(([k, l]) => (
            <button key={k} data-testid={`stats-source-${k}`} onClick={() => setSource(k)}
              className={`px-4 h-9 text-sm transition-colors duration-150 ${source === k ? "bg-[#3b82f6] text-white" : "text-neutral-400 hover:text-white"}`}>{l}</button>
          ))}
        </div>
      </div>
      </div>
      <div className="flex border border-[#262626] w-fit" data-testid="stats-view-tabs">
        {VIEWS.map(([k, l]) => (
          <button key={k} data-testid={`stats-view-${k}`} onClick={() => setView(k)}
            className={`px-4 h-9 text-sm transition-colors duration-150 ${view === k ? "bg-white text-black" : "text-neutral-400 hover:text-white"}`}>{l}</button>
        ))}
      </div>
      {view === "virtual" ? <VirtualStrategies /> : (<>
      <GroupToggles scope="main" onChanged={() => setTick((x) => x + 1)} />
      {asAuto && source !== "live" && source !== "demo" && <AtSimPanel tick={tick} />}
      {s && <GroupTabs group={group} onGroup={setGroup} byGroup={s.by_group} />}
      <BacktestPanel onDone={() => setTick((x) => x + 1)} onShow={() => { setSource("backtest"); setTick((x) => x + 1); }} />
      <MirrorCard onOpen={() => setView("virtual")} />
      {tot && (
        <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-4">
          <Metric testId="stat-n" label="Сделок" value={tot.n} sub={tot.low_sample ? "мало данных" : "выборка ок"} />
          <Metric testId="stat-winrate" label="Винрейт (без БУ)" value={`${tot.winrate}%`} sub={`${tot.wins} / ${tot.losses} · БУ ${tot.be}`} />
          <Metric testId="stat-avg-r" label="Средний R" value={tot.avg_r} tone={tot.avg_r > 0 ? "text-emerald-400" : "text-red-400"} />
          <Metric testId="stat-expectancy" label="Матожидание" value={`${tot.expectancy}R`} />
          <Metric testId="stat-pf" label="Profit factor" value={tot.pf} />
          <Metric testId="stat-skipped" label="Пропущено по риску" value={s.skipped_risk} tone="text-amber-400" />
        </div>
      )}
      {s && (
        <>
          <Panel title="Тепловая карта · пара × стратегия" testId="heatmap-panel">
            <Heatmap matrix={s.matrix} pairs={s.pairs} onSelect={(p) => setPair(p === pair ? "" : p)} selected={pair}
              blocked={s.blocked} basis={s.usd_basis} onToggle={toggleCells}
              onCell={(p, st) => { setPair(p); setStrat(st); document.querySelector("[data-testid=trade-explorer]")?.scrollIntoView({ behavior: "smooth" }); }} />
          </Panel>
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <Panel title="Кривая капитала · портфель" testId="equity-portfolio-panel"><Equity data={s.equity_portfolio} testId="equity-portfolio" /></Panel>
            <Panel title={pair ? `Кривая капитала · ${pair}` : "Кривая капитала · пара (выберите в матрице)"} testId="equity-pair-panel"
              right={pair && <LowSample n={s.by_symbol[pair]?.n || 0} />}>
              {pair ? <Equity data={s.equity_by_pair[pair] || []} testId="equity-pair" /> : <div className="h-64 grid place-items-center text-sm text-neutral-500">Кликните пару слева в тепловой карте</div>}
            </Panel>
          </div>
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <Compare testId="target-compare" title="Тейк по фракталу vs фиксированный" a={s.target_compare.fractal} b={s.target_compare.fixed} la="W фрактал" lb="Фикс. R" />
            <Compare testId="bot-vs-me-stats" title={`Бот против меня · ${s.bot_vs_me.n} решений`} a={s.bot_vs_me.bot} b={s.bot_vs_me.me} la="Бот" lb={`Я (взял ${s.bot_vs_me.took} · ручных ${s.bot_vs_me.manual_n})`} />
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
            <Slice testId="slice-strategy" title="По стратегии" data={s.by_strategy} label={(k) => STRATEGY_NAMES[k] || k} />
            <Slice testId="slice-phase" title="По фазе" data={s.by_phase} label={(k) => PHASE_RU[k] || k} />
            <Slice testId="slice-direction" title="По направлению" data={s.by_direction} label={(k) => (k === "long" ? "Long" : "Short")} />
            <Slice testId="slice-month" title="По месяцу" data={s.by_month} />
          </div>
          <StopOptPanel />
          <VisionPanel kind="main" />
          <EtfComparePanel />
          <PrunePanel source={source} tick={tick} onChanged={() => setTick((x) => x + 1)} />
          <TradeExplorer source={source} asAuto={asAuto} pairs={s.pairs} pair={pair} onPair={setPair} strategy={strat} onStrategy={setStrat} tick={tick} />
        </>
      )}
      </>)}
    </div>
  );
}
