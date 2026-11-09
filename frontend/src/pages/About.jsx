import { useEffect, useState } from "react";
import { toast } from "sonner";
import { api, errMsg, fmtDate } from "@/lib/api";
import { Panel } from "@/components/Primitives";
import { StrategyCard } from "@/components/explain/StrategyCard";
import { PhaseMap, Overlays, ActiveNow } from "@/components/explain/Overlays";

export default function About() {
  const [d, setD] = useState(null);
  useEffect(() => { api.get("/explain/system").then((r) => setD(r.data)).catch((e) => toast.error(errMsg(e))); }, []);
  if (!d) return <div className="font-mono text-xs text-neutral-500 animate-pulse" data-testid="about-loading">система собирает описание…</div>;
  const names = Object.fromEntries(d.strategies.map((s) => [s.key, s.name]));
  const on = d.strategies.filter((s) => s.on).length, ov = d.overlays.filter((o) => o.on).length;
  return (
    <div className="space-y-8" data-testid="about-page">
      <header className="max-w-4xl">
        <div className="text-[11px] uppercase tracking-[0.25em] text-amber-400 font-mono">Описание системы · {fmtDate(d.at)}</div>
        <h1 className="font-display font-black text-4xl sm:text-5xl lg:text-6xl tracking-tight mt-3">Как я торгую</h1>
        <p className="text-neutral-400 mt-4 leading-relaxed">Я — движок FVG Trader. Сначала определяю фазу недельного графика, по ней выбираю стратегию, затем жду на H4 разрыв цены (FVG) или девиацию границы и ставлю вход, стоп и тейк по правилам ниже.
          Сейчас работают {on} из {d.strategies.length} стратегий и {ov} модулей поверх движка. Все цифры в правилах — текущие настройки; статистика — сделки, которые взяла бы автоторговля.</p>
      </header>
      <Panel title="1. Фаза недельного графика выбирает стратегию" testId="about-phases-panel"><PhaseMap phases={d.phases} names={names} /></Panel>
      <section className="space-y-4" data-testid="about-strategies">
        <h2 className="text-base md:text-lg font-semibold text-neutral-200">2. Стратегии: где вход, стоп и тейк</h2>
        {d.strategies.map((s, i) => <StrategyCard key={s.key} s={s} i={i} />)}
      </section>
      <Panel title="3. Общие правила сопровождения" testId="about-common">
        <ul className="space-y-1.5">{d.common.map((x, i) => <li key={i} className="text-sm text-neutral-300">{x}</li>)}</ul>
      </Panel>
      <Panel title="4. Что сейчас включено поверх движка" testId="about-overlays-panel"><Overlays items={d.overlays} /></Panel>
      <Panel title={`5. В работе сейчас · ${d.active.length}`} testId="about-active-panel"><ActiveNow rows={d.active} /></Panel>
    </div>
  );
}
