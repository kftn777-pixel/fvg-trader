import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import { api, errMsg } from "@/lib/api";
import { Panel } from "@/components/Primitives";
import { Switch } from "@/components/ui/switch";

const KEYS = ["indices", "stocks", "commodities"];

const Group = ({ scope, k, g, on, m, busy, onToggle }) => (
  <div data-testid={`groups-${scope}-${k}`} className={`border p-4 transition-colors duration-150 ${on ? "border-[#3b82f6]/60 bg-[#3b82f6]/5" : "border-[#262626]"}`}>
    <div className="flex items-center justify-between mb-2">
      <div className="font-display font-semibold">{g.name} <span className="text-neutral-500 font-mono text-xs">· {g.items.length}</span></div>
      <Switch data-testid={`groups-${scope}-${k}-switch`} disabled={busy} checked={on} onCheckedChange={onToggle} />
    </div>
    <div className="font-mono text-[11px] text-neutral-500 leading-relaxed">{g.items.map((x) => x.symbol).join(" · ")}</div>
    <div className="font-mono text-xs mt-2" data-testid={`groups-${scope}-${k}-stats`}>
      {m ? <span className={m.total_r >= 0 ? "text-emerald-400" : "text-red-400"}>{m.total_r > 0 ? "+" : ""}{m.total_r}R · {m.n} сд · WR {m.winrate}%</span> : <span className="text-neutral-600">статистики пока нет</span>}
    </div>
  </div>
);

export const GroupToggles = ({ scope, onChanged = () => {} }) => {
  const [d, setD] = useState(null);
  const [st, setSt] = useState({});
  const load = useCallback(async () => {
    const r = await api.get("/instruments");
    setD(r.data);
    const s = scope === "main" ? (await api.get("/stats", { params: { source: "backtest" } })).data.by_group
      : Object.fromEntries(Object.entries((await api.get("/breakouts/stats")).data.by_group).map(([k, v]) => [k, { ...v.r, n: v.trades }]));
    setSt(s || {});
  }, [scope]);
  useEffect(() => { load(); }, [load]);
  const busy = d && (scope === "main" ? d.backtest_running : d.bo_rebuilding);
  useEffect(() => {
    if (!busy) return undefined;
    const id = setInterval(() => { load(); onChanged(); }, 5000);
    return () => clearInterval(id);
  }, [busy, load, onChanged]);
  const toggle = async (k, on) => {
    try {
      const r = await api.put(`/instruments/${scope}/${k}`, { on });
      setD(r.data);
      toast(on ? `${d.groups[k].name}: включено${(scope === "main" ? r.data.backtest_running : r.data.bo_rebuilding) ? " — считаю историю" : ""}` : `${d.groups[k].name}: выключено`);
      setTimeout(load, 1500);
      onChanged();
    } catch (e) { toast.error(errMsg(e)); }
  };
  if (!d) return null;
  return (
    <Panel title={`CFD Bybit · ${scope === "main" ? "основной движок" : "сканер пробоев W"}`} testId={`groups-${scope}`}
      right={busy ? <span className="text-xs text-amber-400 animate-pulse" data-testid={`groups-${scope}-busy`}>{scope === "main" ? "идёт бэктест…" : "считаю историю пробоев…"}</span> : null}>
      <p className="text-sm text-neutral-400 mb-4 max-w-4xl">
        Индексы, акции и товары в названиях Bybit MT5. Котировки берутся из TradingView (Bybit не отдаёт цены CFD через API), поэтому уровни могут чуть отличаться от терминала.
        При первом включении группы сразу считается история{scope === "main" ? " (бэктест по всем стратегиям)" : " пробоев"}; статистика по группе — {scope === "main" ? "во вкладках групп на этой странице" : "здесь и в таблице инструментов"}.
      </p>
      <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
        {KEYS.map((k) => <Group key={k} scope={scope} k={k} g={d.groups[k]} on={d[scope][k]} m={st[k]} busy={busy} onToggle={(v) => toggle(k, v)} />)}
      </div>
    </Panel>
  );
};
