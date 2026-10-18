import { useCallback, useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg, fmtDate } from "@/lib/api";
import { Panel } from "@/components/Primitives";
import { Switch } from "@/components/ui/switch";

const sg = (v) => `${v > 0 ? "+" : ""}${v}R`;
const tone = (v) => (v > 0 ? "text-emerald-400" : v < 0 ? "text-red-400" : "text-neutral-400");

const M = ({ label, m, testId }) => (
  <div data-testid={testId} className="border border-[#262626] p-3">
    <div className="text-[11px] uppercase tracking-[0.12em] text-neutral-500 mb-1">{label}</div>
    <div className={`font-mono text-xl font-bold ${tone(m.total_r)}`}>{sg(m.total_r)}</div>
    <div className="font-mono text-[11px] text-neutral-500">{m.n} сд · WR {m.winrate}% · PF {m.pf} · ожид. {m.expectancy}R</div>
  </div>
);

const PairTable = ({ per, names, pairs, auto, onToggle }) => (
  <table className="w-full text-sm" data-testid="beyond-pairs-table">
    <thead><tr className="text-[10px] uppercase tracking-wider text-neutral-500 text-left">
      <th className="pb-2 font-medium">Вкл</th><th className="pb-2 font-medium">Инструмент</th><th className="pb-2 font-medium">Сделок</th>
      <th className="pb-2 font-medium">Без правила</th><th className="pb-2 font-medium">С правилом</th><th className="pb-2 font-medium">Разница</th><th className="pb-2 font-medium">Рекомендация</th>
    </tr></thead>
    <tbody>{Object.entries(per).sort((a, b) => b[1].delta - a[1].delta).map(([s, v]) => (
      <tr key={s} className="border-t border-[#1a1a1a]" data-testid={`beyond-pair-${s}`}>
        <td className="py-1.5"><input type="checkbox" data-testid={`beyond-pair-check-${s}`} checked={pairs.includes(s)} onChange={() => onToggle(s)} /></td>
        <td className="text-xs">{names[s] || s}</td>
        <td className="font-mono text-xs">{v.n}</td>
        <td className={`font-mono text-xs ${tone(v.without.total_r)}`}>{sg(v.without.total_r)}</td>
        <td className={`font-mono text-xs ${tone(v.with.total_r)}`}>{sg(v.with.total_r)} <span className="text-neutral-600">({v.with.n})</span></td>
        <td className={`font-mono text-xs ${tone(v.delta)}`}>{sg(v.delta)}</td>
        <td className="text-xs">{auto.includes(s) ? <span className="text-emerald-400">применять</span> : <span className="text-neutral-600">{v.n < 5 ? "мало сделок" : "не улучшает"}</span>}</td>
      </tr>
    ))}</tbody>
  </table>
);

export const BeyondRule = ({ onChanged, tick }) => {
  const [d, setD] = useState(null);
  const [r, setR] = useState(null);
  const load = useCallback(() => Promise.all([api.get("/breakouts/beyond-rule"), api.get("/breakouts/rules")]).then(([a, b]) => { setD(a.data); setR(b.data); }), []);
  useEffect(() => { load(); }, [load, tick]);
  const busy = r?.status.running || r?.reapplying;
  useEffect(() => {
    if (!busy) return undefined;
    const id = setInterval(load, 3000);
    return () => clearInterval(id);
  }, [busy, load]);
  const put = async (body, msg) => {
    try { await api.put("/breakouts/rules/beyond", body); if (msg) toast(msg); await load(); onChanged(); setTimeout(() => { load(); onChanged(); }, 6000); } catch (e) { toast.error(errMsg(e)); }
  };
  const run = async () => {
    try { await api.post("/breakouts/rules/run"); toast("Пересчёт пар и правил двух FVG запущен (~30–60 с)"); setTimeout(load, 800); } catch (e) { toast.error(errMsg(e)); }
  };
  if (!d || !r) return null;
  const lb = r.last?.beyond;
  const pairs = r.beyond.pairs ?? [];
  const toggle = (s) => put({ pairs: pairs.includes(s) ? pairs.filter((x) => x !== s) : [...pairs, s] });
  return (
    <Panel title="Правило · первый H4 FVG за уровнем пробоя" testId="beyond-rule"
      right={<div className="flex items-center gap-4">
        <button data-testid="beyond-recalc-button" disabled={busy} onClick={run} className="flex items-center gap-2 h-8 px-3 text-xs rounded-sm border border-[#262626] hover:border-neutral-500 disabled:opacity-50">
          <RefreshCw className={`w-3.5 h-3.5 ${busy ? "animate-spin" : ""}`} />{r.status.running ? `Анализ ${r.status.done}/${r.status.total}` : r.reapplying ? "Пересчёт истории…" : "Пересчитать пары"}
        </button>
        <label className="flex items-center gap-2 text-sm text-neutral-300">
          <Switch data-testid="beyond-rule-switch" checked={r.beyond.on} onCheckedChange={(v) => put({ on: v }, v ? "Правило включено для выбранных пар" : "Правило выключено")} />{r.beyond.on ? "Включено" : "Выключено"}
        </label>
      </div>}>
      <p className="text-sm text-neutral-400 mb-4 max-w-4xl">
        Пробой минимума W фрактала: шорт только если первый H4 FVG медвежий и вся зона ниже уровня; пробой максимума — зеркально. Иначе в сделку не входим.
        Правило действует <b className="text-neutral-200">только на отмеченных парах</b> — по умолчанию тех, где оно улучшает итог (≥5 сделок). Список пересчитывается кнопкой и каждое воскресенье (при включённом правиле ручные правки при этом заменяются рекомендацией); галочки можно менять вручную.
      </p>
      <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
        <M testId="beyond-without" label="Все пары · без правила" m={d.without_rule} />
        <M testId="beyond-kept" label="Все пары · остаются с правилом" m={d.kept} />
        <M testId="beyond-dropped" label="Все пары · отсеиваются" m={d.dropped} />
      </div>
      {!lb ? <div className="text-sm text-neutral-500 mt-4">Анализ по парам ещё не запускался — нажмите «Пересчитать пары».</div> : (
        <div className="mt-4 space-y-3">
          <div data-testid="beyond-pairs-summary" className="text-sm border-l-2 border-[#3b82f6] pl-3">
            Рекомендовано пар: <b>{lb.pairs.length}</b> ({lb.pairs.map((s) => r.last.names[s] || s).join(", ") || "—"}) · выигрыш на них за всю историю <span className={tone(lb.delta_selected)}>{sg(lb.delta_selected)}</span>
            {" "}(на всех парах было бы <span className={tone(lb.delta_all_pairs)}>{sg(lb.delta_all_pairs)}</span>).
            <div className="text-xs text-neutral-500 mt-1">Проверка: пары, выбранные по первым 70% истории, на последних 30% дали {sg(lb.test_selected.delta)} на {lb.test_selected.n} сделках
              {lb.test_selected.delta > 0 ? " — подтвердилось" : " — не подтвердилось, используйте осторожно"}. Анализ от {fmtDate(r.last.at)}.</div>
            <div className="text-xs text-neutral-400 mt-1" data-testid="beyond-active-pairs">Сейчас отмечено: {r.beyond.pairs == null ? "все пары (список ещё не задан)" : `${pairs.length} пар`}</div>
          </div>
          <div className="overflow-x-auto scroll-thin max-h-96"><PairTable per={lb.per_pair} names={r.last.names} pairs={pairs} auto={lb.pairs} onToggle={toggle} /></div>
        </div>
      )}
    </Panel>
  );
};
