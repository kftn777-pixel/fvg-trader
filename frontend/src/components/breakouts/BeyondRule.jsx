import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import { api, errMsg } from "@/lib/api";
import { Panel } from "@/components/Primitives";
import { Switch } from "@/components/ui/switch";

const M = ({ label, m, testId }) => (
  <div data-testid={testId} className="border border-[#262626] p-3">
    <div className="text-[11px] uppercase tracking-[0.12em] text-neutral-500 mb-1">{label}</div>
    <div className={`font-mono text-xl font-bold ${m.total_r > 0 ? "text-emerald-400" : m.total_r < 0 ? "text-red-400" : "text-neutral-300"}`}>{m.total_r > 0 ? "+" : ""}{m.total_r}R</div>
    <div className="font-mono text-[11px] text-neutral-500">{m.n} сд · WR {m.winrate}% · PF {m.pf} · ожид. {m.expectancy}R</div>
  </div>
);

export const BeyondRule = ({ onChanged, tick }) => {
  const [d, setD] = useState(null);
  const load = useCallback(() => api.get("/breakouts/beyond-rule").then((r) => setD(r.data)), []);
  useEffect(() => { load(); }, [load, tick]);
  const toggle = async (v) => {
    try {
      await api.put("/breakouts/config", { beyond_only: v });
      toast(v ? "Правило включено: входим только если первый H4 FVG целиком за уровнем пробоя" : "Правило выключено");
      await load(); onChanged();
    } catch (e) { toast.error(errMsg(e)); }
  };
  if (!d) return null;
  return (
    <Panel title="Правило · первый H4 FVG за уровнем пробоя" testId="beyond-rule"
      right={<label className="flex items-center gap-2 text-sm text-neutral-300">
        <Switch data-testid="beyond-rule-switch" checked={d.enabled} onCheckedChange={toggle} />{d.enabled ? "Включено" : "Выключено"}
      </label>}>
      <p className="text-sm text-neutral-400 mb-4 max-w-4xl">
        Пробой минимума W фрактала: шорт только если первый H4 FVG медвежий и вся зона (верхняя граница) ниже уровня. Пробой максимума — зеркально: лонг только при бычьем FVG целиком выше уровня.
        Если FVG выше/ниже уровня, пересекает его или направлен против пробоя — в сделку не входим. Действует на сигналы в Telegram, статистику, самоанализ и код MT5.
      </p>
      <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
        <M testId="beyond-without" label="Без правила (текущие фильтры)" m={d.without_rule} />
        <M testId="beyond-kept" label="Остаются с правилом" m={d.kept} />
        <M testId="beyond-dropped" label="Отсеиваются правилом" m={d.dropped} />
      </div>
      <div data-testid="beyond-details" className="text-xs text-neutral-500 mt-3 font-mono">
        Отсеяно: FVG против пробоя {d.dropped_reasons.against} · пересекает уровень / не за ним {d.dropped_reasons.overlap} ·
        последние 30% истории: без правила {d.test_without.total_r > 0 ? "+" : ""}{d.test_without.total_r}R ({d.test_without.n}) → с правилом {d.test_kept.total_r > 0 ? "+" : ""}{d.test_kept.total_r}R ({d.test_kept.n})
      </div>
    </Panel>
  );
};
