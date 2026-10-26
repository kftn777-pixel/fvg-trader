import { useEffect, useState } from "react";
import { toast } from "sonner";
import { api, errMsg } from "@/lib/api";
import { Switch } from "@/components/ui/switch";

const Num = ({ label, value, step, suffix, onSave, testId, min = 0.000001 }) => {
  const [v, setV] = useState(value);
  useEffect(() => setV(value), [value]);
  return (
    <label className="flex flex-col gap-1 text-[11px] text-neutral-500">{label}
      <span className="flex items-center gap-1.5">
        <input data-testid={testId} type="number" step={step} value={v} onChange={(e) => setV(e.target.value)}
          onBlur={() => Number(v) !== value && Number(v) >= min && onSave(Number(v))}
          className="w-24 h-8 bg-[#0a0a0a] border border-[#262626] px-2 font-mono text-xs text-white outline-none focus:border-[#3b82f6]" />
        <span>{suffix}</span>
      </span>
    </label>
  );
};

export const ExecCosts = ({ testId = "exec-costs" }) => {
  const [c, setC] = useState(null);
  useEffect(() => { api.get("/exec-costs").then((r) => setC(r.data)).catch(() => {}); }, []);
  const save = async (patch) => {
    try { const r = await api.put("/exec-costs", patch); setC((x) => ({ ...x, ...r.data })); toast.success("Сохранено — применится при следующем прогоне"); } catch (e) { toast.error(errMsg(e)); }
  };
  if (!c) return null;
  const known = c.broker?.count > 0;
  return (
    <div data-testid={testId} className="border border-[#262626] p-3 space-y-3">
      <div className="flex flex-wrap items-center gap-x-6 gap-y-2">
        <label className="flex items-center gap-2 text-sm text-neutral-200">
          <Switch data-testid={`${testId}-enabled`} checked={c.enabled} onCheckedChange={(v) => save({ enabled: v })} />Исполнение как у брокера
        </label>
        <label className="flex items-center gap-2 text-sm text-neutral-200">
          <Switch data-testid={`${testId}-broker-only`} checked={c.broker_only} onCheckedChange={(v) => save({ broker_only: v })} />Только символы брокера MT5
        </label>
        <span data-testid={`${testId}-broker`} className="font-mono text-[11px] text-neutral-500">{known ? `${c.broker.company || "брокер"} · ${c.broker.count} символов` : "брокер MT5 не подключён — спред движка, без проверки лота"}</span>
      </div>
      {c.enabled && (
        <div className="flex flex-wrap gap-5">
          <Num testId={`${testId}-deposit`} label="Депозит" value={c.deposit} step="100" suffix="в валюте счёта" onSave={(v) => save({ deposit: v })} />
          <Num testId={`${testId}-risk`} label="Риск на сделку" value={c.risk_pct} step="0.1" suffix="%" onSave={(v) => save({ risk_pct: v })} />
          <Num testId={`${testId}-delay`} label="Задержка исполнения" value={c.delay_s} step="1" min={0} suffix="с" onSave={(v) => save({ delay_s: v })} />
          <Num testId={`${testId}-commission`} label="Комиссия за лот, если нет в истории MT5" value={c.commission} step="0.5" min={0} suffix="туда-обратно" onSave={(v) => save({ commission: v })} />
          <label className="flex items-center gap-2 text-[11px] text-neutral-500 self-end h-8">
            <Switch data-testid={`${testId}-swap`} checked={c.swap} onCheckedChange={(v) => save({ swap: v })} />Своп за перенос через ночь
          </label>
        </div>
      )}
      <p className="text-[11px] text-neutral-600 leading-relaxed">Лот = риск в деньгах / (стоп ÷ размер тика × стоимость тика), вниз до шага лота брокера; меньше минимального лота — сделка пропускается. Из R вычитаются спред брокера (медиана) и проскальзывание 0.8 × ATR(14) H4 × √(задержка ÷ 4 ч) на входах по рынку и выходах по стопу (лимитки и тейки — без него), комиссия за лот (средняя по истории сделок счёта MT5 за 90 дней, иначе ваше число) и своп брокера за каждую ночь в позиции (в среду ×3, в выходные нет; положительный своп добавляется).</p>
    </div>
  );
};
