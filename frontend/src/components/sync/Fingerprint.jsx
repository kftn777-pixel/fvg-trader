const sg = (v) => `${v > 0 ? "+" : ""}${v}R`;

export const Fingerprint = ({ fp, testId }) => (
  <div data-testid={testId} className="font-mono text-xs space-y-0.5">
    <div className="text-white">{fp.trades} сделок · {sg(fp.total_r)} · настройки #{fp.settings_hash}</div>
    <div className="text-neutral-400">{Object.entries(fp.strategies).map(([k, v]) => `${k} ${v.n}/${sg(v.total_r)}`).join(" · ")}</div>
    <div className="text-neutral-500">пробои: {fp.breakouts.events} событий · {fp.breakouts.closed} сделок · {sg(fp.breakouts.total_r)}</div>
  </div>
);
