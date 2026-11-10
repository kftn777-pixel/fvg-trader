import { useEffect, useState } from "react";
import { toast } from "sonner";
import { api, errMsg } from "@/lib/api";
import { Panel, Metric, LowSample } from "@/components/Primitives";
import { Heatmap } from "@/components/Heatmap";
import { StatTiles, EquityGrid, Slices } from "@/components/stats/Report";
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
import { GridRecPanel } from "@/components/stats/GridRecPanel";
import { OpenPositions } from "@/components/OpenPositions";
import { ManualClosed } from "@/components/stats/ManualClosed";
import { PairRank } from "@/components/stats/PairRank";

const VIEWS = [["main", "Основная стратегия"], ["virtual", "Тестовые стратегии"]];

const SOURCES = [["all", "Все"], ["live", "Форвард"], ["backtest", "Бэктест"], ["demo", "Демо"]];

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
  useEffect(() => {
    let live = true;
    api.get("/stats", { params: { source, group: group || undefined, as_auto: asAuto } }).then((r) => { if (live) setS(r.data); });
    return () => { live = false; };
  }, [source, tick, group, asAuto]);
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
      <OpenPositions testId="stats-open-positions" />
      {tot && <StatTiles tot={tot} last={<Metric testId="stat-skipped" label="Пропущено по риску" value={s.skipped_risk} tone="text-amber-400" />} />}
      {s && (
        <>
          <Panel title="Тепловая карта · пара × стратегия" testId="heatmap-panel">
            <Heatmap matrix={s.matrix} pairs={s.pairs} onSelect={(p) => setPair(p === pair ? "" : p)} selected={pair}
              blocked={s.blocked} basis={s.usd_basis} onToggle={toggleCells}
              onCell={(p, st) => { setPair(p); setStrat(st); document.querySelector("[data-testid=trade-explorer]")?.scrollIntoView({ behavior: "smooth" }); }} />
          </Panel>
          <EquityGrid s={s} pair={pair} />
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <Compare testId="target-compare" title="Тейк по фракталу vs фиксированный" a={s.target_compare.fractal} b={s.target_compare.fixed} la="W фрактал" lb="Фикс. R" />
            <Compare testId="bot-vs-me-stats" title={`Бот против меня · ${s.bot_vs_me.n} решений`} a={s.bot_vs_me.bot} b={s.bot_vs_me.me} la="Бот" lb={`Я (взял ${s.bot_vs_me.took} · ручных ${s.bot_vs_me.manual_n})`} />
          </div>
          <ManualClosed mc={s.manual_closed} />
          <PairRank />
          <Slices s={s} />
          <GridRecPanel tick={tick} />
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
