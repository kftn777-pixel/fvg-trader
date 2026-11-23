import { Panel, Metric, LowSample, RValue } from "@/components/Primitives";
import { Switch } from "@/components/ui/switch";
import { STRATEGY_NAMES, PHASE_RU } from "@/lib/api";

const SEV = { high: "border-red-500/50 text-red-300", mid: "border-amber-500/40 text-amber-200" };
const valueLabel = (dim, v) => dim === "Фаза" ? (PHASE_RU[v] || v) : dim === "Направление" ? (v === "long" ? "Long" : "Short")
  : dim === "Тип цели" ? (v === "fractal" ? "W фрактал" : "Фикс. R") : v;

export const SummaryMetrics = ({ d }) => (
  <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-4">
    <Metric testId="self-n" label="Проанализировано" value={d.total.n} sub={d.total.low_sample ? "мало данных" : "выборка ок"} />
    <Metric testId="self-winrate" label="Винрейт (без БУ)" value={`${d.total.winrate}%`} sub={`${d.total.wins ?? "—"} / ${d.total.losses ?? "—"} · БУ ${d.total.be ?? "—"}`} />
    <Metric testId="self-expectancy" label="Матожидание" value={`${d.total.expectancy}R`} tone={d.total.expectancy > 0 ? "text-emerald-400" : "text-red-400"} />
    <Metric testId="self-total" label="Итог" value={`${d.total.total_r}R`} />
    <Metric testId="self-mae" label="Средний MAE" value={`${d.avg_mae}R`} sub="макс. ход против" tone="text-red-300" />
    <Metric testId="self-mfe" label="Средний MFE" value={`${d.avg_mfe}R`} sub="макс. ход в пользу" tone="text-emerald-300" />
  </div>
);

export const Recommendations = ({ items, tog, onRec, onAll }) => (
  <Panel title="Выводы и рекомендации" testId="self-recommendations"
    right={tog && tog.recs.some((x) => x.applicable) && (
      <label className="flex items-center gap-2 text-xs text-neutral-300 cursor-pointer">Применить все
        <Switch data-testid="self-rec-all" checked={tog.all_on} onCheckedChange={onAll} /></label>)}>
    {items.length === 0 ? <div className="text-sm text-neutral-500">Систематических ошибок не найдено.</div> : (
      <ul className="space-y-2">{items.map((r, i) => {
        const t = tog?.recs[i];
        return (
          <li key={i} data-testid={`self-rec-${i}`} className={`border-l-2 pl-3 py-1 text-sm flex items-start gap-3 ${SEV[r.severity] || SEV.mid}`}>
            <div className="flex-1">{r.text}
              {t?.applicable && <div className="text-[11px] text-neutral-500 mt-0.5" data-testid={`self-rec-${i}-changes`}>{t.on ? "применено: " : "применит: "}{t.changes.join(" · ")}</div>}
              {t && !t.applicable && <div className="text-[11px] text-neutral-600 mt-0.5">только совет — автоматически не применяется</div>}
            </div>
            {t?.applicable && <Switch data-testid={`self-rec-${i}-switch`} checked={t.on} onCheckedChange={(v) => onRec(t.key, v)} className="mt-0.5 shrink-0" />}
          </li>);
      })}</ul>
    )}
  </Panel>
);

export const TagBreakdown = ({ tags, n, onPick }) => (
  <Panel title="Диагноз сделок" testId="self-tags" right={onPick && <span className="text-[11px] text-neutral-500">нажмите на группу — структура и выводы</span>}>
    <div className="space-y-1">{Object.entries(tags).filter(([, v]) => v.n > 0).sort((a, b) => b[1].n - a[1].n).map(([k, v]) => (
      <div key={k} data-testid={`self-tag-${k}`} onClick={onPick && (() => onPick(k))} role={onPick ? "button" : undefined}
        className={`grid grid-cols-[1fr_60px_70px] items-center gap-3 text-sm py-1 px-1 -mx-1 ${onPick ? "cursor-pointer hover:bg-[#1a1a1a] transition-colors duration-150" : ""}`}>
        <div>
          <div className="text-neutral-300">{v.label}</div>
          <div className="h-1 bg-[#1a1a1a] mt-1"><div className="h-1 bg-[#a855f7]" style={{ width: `${(v.n / Math.max(n, 1)) * 100}%` }} /></div>
        </div>
        <span className="font-mono text-xs text-neutral-400 text-right">{v.n}</span>
        <span className="text-right text-xs"><RValue r={v.total_r} /></span>
      </div>
    ))}</div>
  </Panel>
);

export const DimTable = ({ title, rows, testId, minSample, skip, onSkip }) => (
  <Panel title={title} testId={testId} right={onSkip && <span className="text-[11px] text-neutral-500">выкл — движок не берёт такие сделки (живая торговля и бэктест)</span>}>
    {rows.length === 0 ? <div className="text-sm text-neutral-500">Нет групп с достаточной выборкой.</div> : (
      <table className="w-full text-sm">
        <thead><tr className="text-[11px] uppercase tracking-wider text-neutral-500 text-left">
          <th className="py-1 font-normal">Срез</th><th className="font-normal">Значение</th><th className="font-normal text-right">N</th>
          <th className="font-normal text-right">Винрейт</th><th className="font-normal text-right">БУ</th><th className="font-normal text-right">Ожид.</th><th className="font-normal text-right">Итог</th>
          {onSkip && <th className="font-normal text-right">Торговать</th>}
        </tr></thead>
        <tbody>{rows.map((r, i) => {
          const off = skip?.includes(`skip:${r.dim}:${r.value}`);
          return (
          <tr key={i} data-testid={`${testId}-row-${i}`} className={`border-t border-[#1a1a1a] transition-opacity duration-150 ${off ? "opacity-50" : ""}`}>
            <td className="py-1.5 text-neutral-500 text-xs">{r.dim}</td>
            <td>{valueLabel(r.dim, r.value)}<LowSample n={r.n} min={minSample} /></td>
            <td className="text-right font-mono text-xs">{r.n}</td>
            <td className="text-right font-mono text-xs">{r.winrate}%</td>
            <td className="text-right font-mono text-xs text-neutral-500">{r.be}</td>
            <td className="text-right font-mono text-xs">{r.expectancy}</td>
            <td className="text-right text-xs"><RValue r={r.total_r} /></td>
            {onSkip && <td className="text-right"><Switch data-testid={`${testId}-row-${i}-switch`} checked={!off} onCheckedChange={(v) => onSkip(r.dim, r.value, v)} /></td>}
          </tr>);
        })}</tbody>
      </table>
    )}
  </Panel>
);

export const SkipChips = ({ skip, onSkip }) => !skip?.length ? null : (
  <div className="flex flex-wrap items-center gap-2 text-xs" data-testid="self-skip-chips">
    <span className="text-neutral-500">Выключено в движке:</span>
    {skip.map((x, i) => (
      <button key={`${x.dim}${x.value}`} data-testid={`self-skip-chip-${i}`} onClick={() => onSkip(x.dim, x.value, true)} title="включить обратно"
        className="border border-red-500/40 text-red-300 px-2 h-6 hover:bg-red-500/10 transition-colors duration-150">{x.dim}: {valueLabel(x.dim, x.value)} ✕</button>))}
  </div>
);

export const TargetCompare = ({ tc, variants }) => (
  <Panel title="Цели: факт vs фикс 2R / 3R vs W фрактал vs без БУ" testId="self-target-compare">
    <div className="overflow-x-auto scroll-thin">
      <table className="w-full text-sm">
        <thead><tr className="text-[11px] uppercase tracking-wider text-neutral-500 text-left">
          <th className="py-1 font-normal">Стратегия</th>
          {Object.entries(variants).map(([k, l]) => <th key={k} className="font-normal text-right">{l}</th>)}
        </tr></thead>
        <tbody>{Object.entries(tc).map(([st, v]) => (
          <tr key={st} data-testid={`self-tc-row-${st}`} className="border-t border-[#1a1a1a]">
            <td className="py-2">{STRATEGY_NAMES[st] || st}</td>
            {Object.keys(variants).map((k) => (
              <td key={k} className={`text-right ${v.best === k ? "bg-emerald-500/10" : ""}`}>
                <div className="text-xs"><RValue r={v[k].total_r} /></div>
                <div className="font-mono text-[10px] text-neutral-500">{v[k].n} · {v[k].winrate}% · БУ {v[k].be ?? 0} · {v[k].expectancy}</div>
              </td>
            ))}
          </tr>
        ))}</tbody>
      </table>
    </div>
    <p className="text-[11px] text-neutral-600 mt-3">Каждая закрытая сделка перепроиграна по свечам H4 с теми же входом и стопом, но другой целью. Подсвечен лучший вариант. Под итогом: сделок · винрейт (без БУ) · сделок в БУ · матожидание. W фрактал — ближайший неснятый недельный фрактал на момент сетапа (≥1R).</p>
  </Panel>
);
