import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowRight, Info } from "lucide-react";
import { api } from "@/lib/api";
import { useAuth } from "@/context/AuthContext";
import { HeroKpis, EquityChart, YearlyBars } from "@/components/showcase/Charts";
import { BalanceChart } from "@/components/showcase/BalanceChart";
import { Explainer, StrategyCards, AssetBreakdown, BestTrades } from "@/components/showcase/Sections";

const H2 = ({ children, sub }) => (
  <div className="mb-6"><h2 className="font-display font-black text-2xl sm:text-3xl tracking-tight">{children}</h2>{sub && <p className="text-sm text-neutral-500 mt-1">{sub}</p>}</div>
);

const Cta = () => {
  const { user, setAskLogin } = useAuth();
  return (
    <div className="border border-[#262626] bg-[#111111] p-8 sm:p-12 flex flex-col md:flex-row md:items-center gap-6" data-testid="showcase-cta">
      <div className="flex-1">
        <h2 className="font-display font-black text-3xl sm:text-4xl tracking-tight">Свой кабинет с этими стратегиями</h2>
        <p className="text-neutral-400 mt-2">Сигналы в ваш Telegram, автоторговля через MT5 или Bybit, свой бэктест и настройки. 7 дней бесплатно.</p>
      </div>
      <div className="flex flex-col sm:flex-row gap-3">
        {!user && <button data-testid="showcase-cta-trial" onClick={() => setAskLogin(true)} className="min-h-12 py-3 px-6 bg-[#eab308] hover:bg-[#facc15] text-black font-medium inline-flex items-center justify-center gap-2 transition-colors duration-200">Начать 7 дней бесплатно<ArrowRight className="w-4 h-4" /></button>}
        <Link to="/" data-testid="showcase-cta-terminal" className="min-h-12 py-3 px-6 border border-[#262626] hover:border-neutral-500 inline-flex items-center justify-center transition-colors duration-200">Смотреть терминал</Link>
      </div>
    </div>
  );
};

export default function Showcase() {
  const [d, setD] = useState(null);
  useEffect(() => { api.get("/showcase").then((r) => setD(r.data)).catch(() => setD({ empty: true })); }, []);
  if (!d) return <div className="font-mono text-xs text-neutral-500 animate-pulse" data-testid="showcase-loading">считаем результаты…</div>;
  if (d.empty) return <p className="text-neutral-500" data-testid="showcase-empty">Результаты бэктеста пока не готовы.</p>;
  return (
    <div className="space-y-16 md:space-y-20 pb-12" data-testid="showcase-page">
      <section className="space-y-8 fade-up">
        <div className="max-w-3xl">
          <div className="text-[11px] uppercase tracking-[0.25em] text-[#eab308] font-mono">Бэктест{d.basis?.fwd_start ? " + форвард" : ""} · {d.period[0].slice(0, 4)}–{d.period[1].slice(0, 4)} · {d.pairs} инструментов</div>
          <h1 className="font-display font-black text-4xl sm:text-5xl lg:text-6xl tracking-tight leading-[1.02] mt-4">Результаты стратегий FVG Trader</h1>
          <p className="text-neutral-400 mt-4 leading-relaxed" data-testid="showcase-basis">{d.total.n.toLocaleString("ru-RU")} сделок по FVG и фракталам Вильямса на W/D/H4 — форекс, индексы, акции и товары. Только сделки, которые взяла бы автоторговля по текущим правилам (как «Как в автоторговле» в Статистике){d.basis?.fwd_start ? `; с ${d.basis.fwd_start.split("-").reverse().join(".")} — живые сигналы форварда (${d.basis.n_fwd} сделок)` : ""}. Доходность в % — при риске {d.risk_pct}% на сделку без реинвестирования; со сложным процентом — ниже.</p>
        </div>
        <HeroKpis d={d} />
      </section>
      <section className="grid grid-cols-1 lg:grid-cols-3 gap-6"><EquityChart d={d} /><YearlyBars d={d} /></section>
      <section><BalanceChart d={d} /></section>
      <section><Explainer d={d} /></section>
      <section><H2 sub="Каждая стратегия — отдельный набор правил входа, стопа и цели">Стратегии</H2><StrategyCards d={d} /></section>
      <section><H2 sub="Одни и те же правила на разных рынках">По классам активов</H2><AssetBreakdown d={d} /></section>
      <section><H2 sub="Самые сильные движения, которые поймала система">Лучшие сделки</H2><BestTrades d={d} /></section>
      <Cta />
      <p className="text-xs text-neutral-600 flex gap-2 max-w-3xl" data-testid="showcase-disclaimer"><Info className="w-4 h-4 shrink-0" />Бэктест на исторических данных, не гарантия будущих результатов. Реальная торговля включает спреды, проскальзывание и задержки исполнения. Торговля с плечом связана с высоким риском потери капитала.</p>
    </div>
  );
}
