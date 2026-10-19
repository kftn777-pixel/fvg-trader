import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import { api, errMsg, fmtDate } from "@/lib/api";
import { Panel } from "@/components/Primitives";
import { Switch } from "@/components/ui/switch";

const sg = (v) => `${v > 0 ? "+" : ""}${v}R`;
const tone = (v) => (v > 0 ? "text-emerald-400" : v < 0 ? "text-red-400" : "text-neutral-400");

const M = ({ label, m, extra, testId }) => (
  <div data-testid={testId} className="border border-[#262626] p-3">
    <div className="text-[11px] uppercase tracking-[0.12em] text-neutral-500 mb-1">{label}</div>
    <div className={`font-mono text-xl font-bold ${tone(m.total_r)}`}>{sg(m.total_r)}</div>
    <div className="font-mono text-[11px] text-neutral-500">{m.n} сд · WR {m.winrate}% · PF {m.pf}{extra ? ` · ${extra}` : ""}</div>
  </div>
);

const Row = ({ s, v, name, on, rec, onToggle }) => (
  <tr className="border-t border-[#1a1a1a]" data-testid={`dfvg-pair-${s}`}>
    <td className="py-1.5"><input type="checkbox" data-testid={`dfvg-pair-check-${s}`} checked={on} onChange={() => onToggle(s)} /></td>
    <td className="text-xs">{name}</td>
    <td className="font-mono text-xs">{v.n} <span className="text-neutral-600">({v.entered} вх / {v.cancelled} отм)</span></td>
    <td className={`font-mono text-xs ${tone(v.without.total_r)}`}>{sg(v.without.total_r)}</td>
    <td className={`font-mono text-xs ${tone(v.with.total_r)}`}>{sg(v.with.total_r)}</td>
    <td className={`font-mono text-xs ${tone(v.delta)}`}>{sg(v.delta)}</td>
    <td className="text-xs">{rec ? <span className="text-emerald-400">применять</span> : <span className="text-neutral-600">{v.n < 3 ? "мало сделок" : "не улучшает"}</span>}</td>
  </tr>
);

export const DfvgRule = ({ onChanged, tick }) => {
  const [r, setR] = useState(null);
  const load = useCallback(() => api.get("/breakouts/rules").then((x) => setR(x.data)), []);
  useEffect(() => { load(); }, [load, tick]);
  const busy = r?.status.running || r?.reapplying;
  useEffect(() => {
    if (!busy) return undefined;
    const id = setInterval(load, 3000);
    return () => clearInterval(id);
  }, [busy, load]);
  const put = async (body, msg) => {
    try { await api.put("/breakouts/rules/dfvg", body); if (msg) toast(msg); await load(); onChanged(); setTimeout(() => { load(); onChanged(); }, 6000); } catch (e) { toast.error(errMsg(e)); }
  };
  if (!r) return null;
  const rep = r.last?.dfvg;
  const cfg = r.config?.dfvg || { on: false, pairs: [] };
  const toggle = (s) => put({ pairs: cfg.pairs.includes(s) ? cfg.pairs.filter((x) => x !== s) : [...cfg.pairs, s] });
  return (
    <Panel title="Правило · дневной FVG на пути к цели" testId="dfvg-rule"
      right={<label className="flex items-center gap-2 text-sm text-neutral-300">
        <Switch data-testid="dfvg-rule-switch" disabled={busy} checked={cfg.on} onCheckedChange={(v) => put({ on: v }, v ? "Правило D FVG включено для выбранных пар" : "Правило D FVG выключено")} />{cfg.on ? "Включено" : "Выключено"}
      </label>}>
      <p className="text-sm text-neutral-400 mb-4 max-w-4xl">
        Сигнал по H4 FVG готов, но между входом и целью есть дневной имбаланс, ближний край которого ближе <b className="text-neutral-200">1/3 пути</b> до цели — вход откладывается.
        Ждём (до 30 свечей H4), пока цена зайдёт в D FVG и <b className="text-neutral-200">закрепится телом за дальним краем</b> в сторону цели → вход по рынку, стоп за ближайший H4 фрактал, цель прежняя, R:R ≥ 2.
        Закрепление телом обратно за ближним краем — сделку отменяем. Действует только на отмеченных парах.
      </p>
      {!rep ? <div className="text-sm text-neutral-500" data-testid="dfvg-no-analysis">Анализ ещё не запускался — нажмите «Пересчитать пары» в панели «FVG за уровнем пробоя».</div> : <>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
          <M testId="dfvg-without" label={`Затронутые сделки · без правила`} m={rep.without} />
          <M testId="dfvg-with" label="Те же сигналы · с правилом" m={rep.with} extra={`отменено ${rep.cancelled}`} />
          <div data-testid="dfvg-delta" className="border border-[#262626] p-3">
            <div className="text-[11px] uppercase tracking-[0.12em] text-neutral-500 mb-1">Разница · все пары / рекомендованные</div>
            <div className="font-mono text-xl font-bold"><span className={tone(rep.delta_all)}>{sg(rep.delta_all)}</span> <span className="text-neutral-600">/</span> <span className={tone(rep.delta_selected)}>{sg(rep.delta_selected)}</span></div>
            <div className="font-mono text-[11px] text-neutral-500">правило затронуло {rep.n} из {rep.events} сигналов</div>
          </div>
        </div>
        <div className="text-sm border-l-2 border-[#3b82f6] pl-3 mt-4" data-testid="dfvg-summary">
          Рекомендовано пар: <b>{rep.pairs.length}</b> ({rep.pairs.map((s) => r.last.names[s] || s).join(", ") || "—"}).
          <div className="text-xs text-neutral-500 mt-1">Проверка: пары по первым 70% истории на последних 30% дали {sg(rep.test_selected.delta)} на {rep.test_selected.n} сделках
            {rep.confirmed ? " — подтвердилось" : " — не подтвердилось, используйте осторожно"}. Анализ от {fmtDate(r.last.at)}. Сейчас отмечено: {cfg.pairs.length} пар.</div>
        </div>
        <div className="overflow-x-auto scroll-thin max-h-96 mt-3">
          <table className="w-full text-sm" data-testid="dfvg-pairs-table">
            <thead><tr className="text-[10px] uppercase tracking-wider text-neutral-500 text-left">
              <th className="pb-2 font-medium">Вкл</th><th className="pb-2 font-medium">Инструмент</th><th className="pb-2 font-medium">Сигналов</th>
              <th className="pb-2 font-medium">Без правила</th><th className="pb-2 font-medium">С правилом</th><th className="pb-2 font-medium">Разница</th><th className="pb-2 font-medium">Рекомендация</th>
            </tr></thead>
            <tbody>{Object.entries(rep.per_pair).sort((a, b) => b[1].delta - a[1].delta).map(([s, v]) => (
              <Row key={s} s={s} v={v} name={r.last.names[s] || s} on={cfg.pairs.includes(s)} rec={rep.pairs.includes(s)} onToggle={toggle} />
            ))}</tbody>
          </table>
        </div>
      </>}
    </Panel>
  );
};
