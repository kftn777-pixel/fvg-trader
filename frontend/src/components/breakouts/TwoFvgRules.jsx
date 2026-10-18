import { Fragment, useCallback, useEffect, useState } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg } from "@/lib/api";
import { Panel } from "@/components/Primitives";
import { Switch } from "@/components/ui/switch";

const sg = (v) => `${v > 0 ? "+" : ""}${v}R`;
const tone = (v) => (v > 0 ? "text-emerald-400" : v < 0 ? "text-red-400" : "text-neutral-400");

const Pairs = ({ rule, names, cfg, onPairs }) => {
  const sel = cfg?.pairs ?? rule.pairs;
  return (
    <div className="flex flex-wrap gap-1.5 py-2">
      {Object.entries(rule.per_pair).sort((a, b) => b[1].delta - a[1].delta).map(([s, v]) => (
        <label key={s} className={`text-[11px] font-mono border px-2 py-0.5 cursor-pointer ${sel.includes(s) ? "border-[#3b82f6] text-white" : "border-[#262626] text-neutral-500"}`}>
          <input type="checkbox" className="mr-1 align-middle" data-testid={`rule-pair-${s}`} checked={sel.includes(s)}
            onChange={() => onPairs(sel.includes(s) ? sel.filter((x) => x !== s) : [...sel, s])} />
          {names[s] || s} <span className={tone(v.delta)}>{sg(v.delta)}</span> <span className="text-neutral-600">({v.n})</span>
        </label>
      ))}
    </div>
  );
};

export const TwoFvgRules = ({ onChanged, tick }) => {
  const [d, setD] = useState(null);
  const [open, setOpen] = useState("");
  const [all, setAll] = useState(false);
  const load = useCallback(() => api.get("/breakouts/rules").then((r) => setD(r.data)), []);
  useEffect(() => { load(); }, [load, tick]);
  const put = async (rid, body) => {
    try { await api.put(`/breakouts/rules/${rid}`, body); await load(); onChanged(); setTimeout(() => { load(); onChanged(); }, 6000); } catch (e) { toast.error(errMsg(e)); }
  };
  if (!d) return null;
  const l = d.last;
  if (!l) return <Panel title="Правила двух FVG после пробоя" testId="two-fvg-rules"><div className="text-sm text-neutral-500">Нажмите «Пересчитать пары» в панели выше — анализ считает и эти правила.</div></Panel>;
  const rows = Object.entries(l.rules).sort((a, b) => b[1].delta_all - a[1].delta_all);
  const shown = all ? rows : rows.filter(([rid, r]) => r.delta_all > 0 || d.config[rid]?.on || rid.startsWith("rev_"));
  const revs = rows.filter(([rid]) => rid.startsWith("rev_"));
  return (
    <Panel title="Правила двух FVG после пробоя · 2-й H4 FVG пока сделка по 1-му открыта" testId="two-fvg-rules">
      <p className="text-sm text-neutral-400 mb-3 max-w-4xl">
        Вход по первому FVG делается сразу. Если пока сделка открыта появляется второй H4 FVG (≥ порога ATR, до 30 свечей), правило решает: «закрыть и войти по 2-му» (переворот или перезаход, новые SL/TP) или «закрыть по рынку».
        Итог сравнивается с удержанием сделки по 1-му. Каждое правило включается отдельно и действует только на отмеченных парах (по умолчанию — где оно улучшает итог, ≥3 случаев).
        Если на паре включено несколько правил, срабатывает то, у которого выше «Разница · все пары». Включённые правила раз в неделю получают свежий список пар (ручные правки перезаписываются).
      </p>
      <div data-testid="two-fvg-summary" className="text-xs font-mono text-neutral-500 mb-3">
        Закрытых сделок {l.events} · из них со 2-м FVG до выхода {l.with_second} · лучший порог переворота: {l.rules[l.best_reverse].label}
      </div>
      <div className="grid md:grid-cols-3 gap-3 mb-4" data-testid="reverse-compare">
        {revs.map(([rid, r]) => (
          <div key={rid} className={`border p-3 ${rid === l.best_reverse ? "border-[#3b82f6]" : "border-[#262626]"}`} data-testid={`reverse-${rid}`}>
            <div className="text-xs text-neutral-300">{r.label} → переворот</div>
            <div className={`font-mono text-lg font-bold ${tone(r.delta_all)}`}>{sg(r.delta_all)}</div>
            <div className="font-mono text-[11px] text-neutral-500">случаев {r.n} · держать {sg(r.keep_r)} → переворот {sg(r.action_r)} · проверка 30% {sg(r.delta_test)}</div>
          </div>
        ))}
      </div>
      <div className="overflow-x-auto scroll-thin">
        <table className="w-full text-sm" data-testid="two-fvg-table">
          <thead><tr className="text-[10px] uppercase tracking-wider text-neutral-500 text-left">
            <th className="pb-2 font-medium" /><th className="pb-2 font-medium">Условие</th><th className="pb-2 font-medium">Действие</th><th className="pb-2 font-medium">Случаев</th>
            <th className="pb-2 font-medium">Держать → с правилом</th><th className="pb-2 font-medium">Разница · все пары</th><th className="pb-2 font-medium">Проверка 30% (отобр. пары)</th>
            <th className="pb-2 font-medium">Пар</th><th className="pb-2 font-medium">Вкл</th>
          </tr></thead>
          <tbody>{shown.map(([rid, r], i) => {
            const c = d.config[rid];
            return (
              <Fragment key={rid}>
                <tr className="border-t border-[#1a1a1a]" data-testid={`rule-row-${i}`}>
                  <td className="py-1.5"><button data-testid={`rule-expand-${rid}`} onClick={() => setOpen(open === rid ? "" : rid)} className="text-neutral-500 hover:text-white">
                    {open === rid ? <ChevronDown className="w-4 h-4" /> : <ChevronRight className="w-4 h-4" />}</button></td>
                  <td className="text-xs">{r.label}</td>
                  <td className="text-xs text-neutral-400">{r.action_label}</td>
                  <td className="font-mono text-xs">{r.n}</td>
                  <td className="font-mono text-xs"><span className={tone(r.keep_r)}>{sg(r.keep_r)}</span> → <span className={tone(r.action_r)}>{sg(r.action_r)}</span></td>
                  <td className={`font-mono text-xs ${tone(r.delta_all)}`}>{sg(r.delta_all)}</td>
                  <td className="font-mono text-xs"><span className={tone(r.test_selected.delta)}>{sg(r.test_selected.delta)}</span> <span className="text-neutral-600">({r.test_selected.n})</span>
                    {r.confirmed && <span className="ml-2 text-[10px] text-emerald-400">подтв.</span>}</td>
                  <td className="font-mono text-xs">{(c?.pairs ?? r.pairs).length}</td>
                  <td><Switch data-testid={`rule-switch-${rid}`} checked={!!c?.on} onCheckedChange={(v) => put(rid, { on: v })} /></td>
                </tr>
                {open === rid && <tr><td /><td colSpan={8}><Pairs rule={r} names={l.names} cfg={c} onPairs={(p) => put(rid, { pairs: p })} /></td></tr>}
              </Fragment>
            );
          })}</tbody>
        </table>
      </div>
      <button data-testid="two-fvg-show-all" onClick={() => setAll((x) => !x)} className="mt-2 text-xs text-neutral-500 hover:text-white">{all ? "Показать только полезные" : `Показать все ${rows.length} правил`}</button>
      <p className="text-[11px] text-neutral-600 mt-2">«Проверка 30%»: пары отбираются по первым 70% истории, результат — на последних 30%; «подтв.» — ≥3 случаев и плюс. Включённые правила меняют сделки в статистике, графиках и сигналах Telegram (сообщение «закрыть/открыть»). В код MT5 правила двух FVG пока не переносятся.</p>
    </Panel>
  );
};
