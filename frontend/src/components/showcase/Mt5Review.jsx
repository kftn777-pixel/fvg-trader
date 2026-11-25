import { useCallback, useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import { api, errMsg, fmtDate } from "@/lib/api";
import { Metric, Panel } from "@/components/Primitives";
import { Advice, GroupTable, ManualTable, Slices } from "@/components/showcase/Mt5Parts";

const money = (v, cur) => (v == null ? "—" : `${v.toLocaleString("ru-RU", { maximumFractionDigits: 2 })} ${cur}`);
const signed = (v, cur) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v.toLocaleString("ru-RU", { maximumFractionDigits: 2 })}${cur ? ` ${cur}` : ""}`);
const tone = (v) => (v > 0 ? "text-emerald-400" : v < 0 ? "text-red-400" : "text-white");

const Account = ({ d }) => {
  const a = d.account, t = d.total, cur = a.currency;
  return (
    <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-2" data-testid="mt5-kpis">
      <Metric label="Баланс MT5" value={money(a.balance, cur)} sub={a.account ? `счёт ${a.account}${a.server ? ` · ${a.server}` : ""}` : "советник не подключён"} testId="mt5-balance" />
      <Metric label="Средства" value={money(a.equity, cur)} sub={a.online_at ? `обновлено ${fmtDate(a.online_at)}` : ""} testId="mt5-equity" />
      <Metric label="Рост счёта" value={a.growth_pct == null ? "—" : `${a.growth_pct > 0 ? "+" : ""}${a.growth_pct}%`} tone={tone(a.growth_pct)}
        sub={a.start ? `от ${money(a.start, cur)} до первых сделок` : ""} testId="mt5-growth" />
      <Metric label="Прибыль сделок" value={signed(t.profit, cur)} tone={tone(t.profit)} sub={`${t.r > 0 ? "+" : ""}${t.r}R`} testId="mt5-profit" />
      <Metric label="Сделок · винрейт" value={`${t.n} · ${t.winrate}%`} sub={`ожидание ${t.avg_r}R`} testId="mt5-n" />
      <Metric label="Профит-фактор" value={t.pf} testId="mt5-pf" />
    </div>
  );
};

const Manual = ({ m }) => (
  <Panel title="Ручные закрытия: вы против сигнала" testId="mt5-manual">
    <div className="grid grid-cols-2 md:grid-cols-5 gap-2 mb-4">
      <Metric label="Закрыто вручную" value={m.n} sub={`из них в MT5: ${m.in_mt5}`} testId="mt5-manual-n" />
      <Metric label="Итог вручную" value={`${m.manual_r > 0 ? "+" : ""}${m.manual_r}R`} tone={tone(m.manual_r)} sub={`${m.resolved} с известным исходом`} testId="mt5-manual-r" />
      <Metric label="Если бы не трогали" value={`${m.auto_r > 0 ? "+" : ""}${m.auto_r}R`} tone={tone(m.auto_r)} sub="стоп / тейк / безубыток сигнала" testId="mt5-manual-auto" />
      <Metric label="Вмешательство дало" value={`${m.delta > 0 ? "+" : ""}${m.delta}R`} tone={tone(m.delta)} testId="mt5-manual-delta" />
      <Metric label="Рано / вовремя" value={`${m.early_tp} / ${m.saved_sl}`} sub="ушли бы в тейк / в стоп" testId="mt5-manual-split" />
    </div>
    {m.rows.length ? <ManualTable rows={m.rows} /> : <div className="text-sm text-neutral-500">Ручных закрытий пока нет.</div>}
  </Panel>
);

const Execution = ({ d }) => {
  const e = d.execution, s = d.skipped;
  return (
    <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
      <Panel title="Исполнение у брокера" testId="mt5-execution">
        <div className="grid grid-cols-2 gap-2">
          <Metric label="Проскальзывание входа" value={e.slip_avg == null ? "—" : `${e.slip_avg > 0 ? "+" : ""}${e.slip_avg}R`} tone={tone(e.slip_avg)} sub={`${e.fills} входов`} testId="mt5-slip" />
          <Metric label="Брокер против журнала" value={e.div_avg == null ? "—" : `${e.div_avg > 0 ? "+" : ""}${e.div_avg}R`} tone={tone(e.div_avg)}
            sub={`${e.div_n} сделок${e.worst ? ` · хуже всего ${e.worst}` : ""}`} testId="mt5-divergence" />
        </div>
        <div className="mt-3 text-xs text-neutral-400" data-testid="mt5-rejects">{e.rejects.length ? e.rejects.map((r) => <div key={r.text}>Отклонено {r.n}× — {r.text}</div>) : "Отклонённых ордеров нет."}</div>
      </Panel>
      <Panel title="Пропущено лимитами риска" testId="mt5-skipped">
        <div className="grid grid-cols-2 gap-2">
          <Metric label="Сигналов не открыто" value={s.n} sub={`${s.closed} уже закрылись в журнале`} testId="mt5-skipped-n" />
          <Metric label="Их итог по журналу" value={`${s.r > 0 ? "+" : ""}${s.r}R`} tone={tone(s.r)} testId="mt5-skipped-r" />
        </div>
        <div className="mt-3 space-y-1 text-xs text-neutral-400">{s.by.map((b) => <div key={b.key}>{b.key}: {b.n} · <span className={tone(b.r)}>{b.r > 0 ? "+" : ""}{b.r}R</span></div>)}</div>
      </Panel>
    </div>
  );
};

/** «Результаты → MT5 и ручные»: real account results, hand closes vs the signal, execution, skipped signals and advice. */
export const Mt5Review = () => {
  const [d, setD] = useState(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const load = useCallback((fresh) => {
    setBusy(true);
    return api.get("/results/mt5", { params: { fresh } }).then((r) => { setD(r.data); setErr(""); }).catch((e) => setErr(errMsg(e))).finally(() => setBusy(false));
  }, []);
  useEffect(() => { load(false); }, [load]);
  if (err) return <div className="text-sm text-red-400" data-testid="mt5-error">{err}</div>;
  if (!d) return <div className="font-mono text-xs text-neutral-500 animate-pulse" data-testid="mt5-loading">разбираем сделки MT5…</div>;
  const cur = d.account.currency;
  return (
    <div className="space-y-6" data-testid="mt5-review">
      <div className="flex flex-wrap items-end gap-4">
        <div>
          <h1 className="font-display font-black text-3xl sm:text-5xl tracking-tight break-words">Счёт MT5 и ручные закрытия</h1>
          <p className="text-sm text-neutral-500 mt-2">Реальные сделки советника, ваши ручные выходы против сигнала и советы, где счёт теряет деньги. Пересчёт {fmtDate(d.at)}.</p>
        </div>
        <button data-testid="mt5-refresh" onClick={() => load(true)} disabled={busy}
          className="ml-auto h-9 px-3 flex items-center gap-2 border border-[#262626] text-sm hover:border-neutral-500 disabled:opacity-50 transition-colors duration-150">
          <RefreshCw className={`w-4 h-4 ${busy ? "animate-spin" : ""}`} />Пересчитать</button>
      </div>
      {!d.has_mt5 && <div className="text-sm text-neutral-400 border-l-2 border-[#eab308] pl-3" data-testid="mt5-not-connected">Советник MT5 ещё не присылал сделки в этом окружении — ниже ручные закрытия и пропущенные сигналы из журнала.</div>}
      <Account d={d} />
      <Advice items={d.advice} cur={cur} />
      {d.total.n > 0 && <Panel title="Чем закрывались сделки" testId="mt5-reasons"><div className="overflow-x-auto scroll-thin"><GroupTable rows={d.by_reason} first="Закрытие" testId="mt5-reasons-table" cur={cur} /></div></Panel>}
      <Manual m={d.manual} />
      {d.total.n > 0 && <Slices by={d.by} cur={cur} />}
      <Execution d={d} />
    </div>
  );
};
