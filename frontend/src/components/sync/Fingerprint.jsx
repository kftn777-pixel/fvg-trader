const sg = (v) => `${v > 0 ? "+" : ""}${v}R`;

export const Fingerprint = ({ fp, testId }) => (
  <div data-testid={testId} className="font-mono text-xs space-y-0.5">
    <div className="text-white">{fp.trades} сделок · {sg(fp.total_r)} · настройки #{fp.settings_hash}</div>
    <div className="text-neutral-400">{Object.entries(fp.strategies).map(([k, v]) => `${k} ${v.n}/${sg(v.total_r)}`).join(" · ")}</div>
    <div className="text-neutral-500">пробои: {fp.breakouts.events} событий · {fp.breakouts.closed} сделок · {sg(fp.breakouts.total_r)}</div>
    {fp.bt && <div className="text-neutral-500" data-testid={`${testId}-bt`}>бэктест как в автоторговле: {Number(fp.bt.final).toLocaleString("ru-RU", { maximumFractionDigits: 0 })} $ · просадка −{fp.bt.max_dd_pct}% · взято {fp.bt.taken}/{fp.bt.signals}
      {fp.bt.margin_min != null && ` · мин. до MC ${fp.bt.margin_min}%`} · 1:{fp.bt.lev}, MC {fp.bt.mc}%{fp.bt.guard ? ` · защита ${fp.bt.guard}` : ""}</div>}
  </div>
);
