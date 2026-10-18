import { useCallback, useEffect, useState } from "react";
import { ShieldHalf } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg, fmtDate } from "@/lib/api";
import { Panel } from "@/components/Primitives";

const sg = (v) => `${v > 0 ? "+" : ""}${v}R`;
const tone = (v) => (v > 0 ? "text-emerald-400" : v < 0 ? "text-red-400" : "text-neutral-400");
const R = ({ m }) => <span className={`font-mono text-xs ${tone(m.total_r)}`}>{sg(m.total_r)}<span className="text-neutral-600"> · {m.n}</span></span>;
const ST = { proposed: "предложен", applied: "применён", rolled_back: "откатан", rejected: "отклонён", rejected_auto: "не предложен", superseded: "заменён", expired: "устарел" };
const same = (a, b) => a.buf === b.buf && a.mult === b.mult && a.tp === b.tp && (a.trail ?? null) === (b.trail ?? null);

export const StopTable = ({ rows, current, testId }) => (
  <table className="w-full text-sm" data-testid={testId}>
    <thead><tr className="text-[10px] uppercase tracking-wider text-neutral-500 text-left">
      <th className="pb-2 font-medium">Вариант стопа</th><th className="pb-2 font-medium">Вся история · N</th><th className="pb-2 font-medium">Обучение 70%</th>
      <th className="pb-2 font-medium">Проверка 30%</th><th className="pb-2 font-medium">WR</th><th className="pb-2 font-medium">PF</th><th className="pb-2 font-medium">Ожид.</th>
    </tr></thead>
    <tbody>{rows.map((r, i) => (
      <tr key={i} data-testid={`${testId}-row-${i}`} className={`border-t border-[#1a1a1a] ${current && same(r, current) ? "bg-[#3b82f6]/10" : ""}`}>
        <td className="py-1.5 text-xs">{r.label}{current && same(r, current) && <span className="ml-2 text-[10px] text-[#3b82f6]">сейчас</span>}</td>
        <td><R m={r.all} /></td><td><R m={r.train} /></td><td><R m={r.test} /></td>
        <td className="font-mono text-xs">{r.all.winrate}%</td><td className="font-mono text-xs">{r.all.pf}</td><td className="font-mono text-xs">{r.all.expectancy}R</td>
      </tr>
    ))}</tbody>
  </table>
);

const Pkg = ({ p, onAct, i }) => {
  const pairs = p.kind === "stop_pairs";
  const id = `${pairs ? "pairs" : "stop"}-${i}`;
  return (
    <div data-testid={`stop-pkg-${id}`} className={`text-xs border-l-2 ${pairs ? "border-[#c084fc]" : "border-[#3b82f6]"} pl-3 py-1 flex flex-wrap items-center gap-3`}>
      <span className="text-neutral-400">{fmtDate(p.created_at)}</span>
      {pairs ? <span>По парам · <span className="text-white">{p.to_label}</span></span>
        : <span>{p.to ? <>{p.from_label} → <span className="text-white">{p.to_label}</span></> : "без изменений"}</span>}
      {p.metrics?.cand && <span className="font-mono">проверка 30%: {sg(p.metrics.base.test.total_r)} → <span className={tone(p.metrics.cand.test.total_r - p.metrics.base.test.total_r)}>{sg(p.metrics.cand.test.total_r)}</span></span>}
      {pairs && <span className="font-mono">выигрыш: обучение <span className={tone(p.metrics.gain_train)}>{sg(p.metrics.gain_train)}</span> · проверка 30% <span className={tone(p.metrics.gain_test)}>{sg(p.metrics.gain_test)}</span></span>}
      <span data-testid={`stop-pkg-status-${id}`} className="text-neutral-500">{ST[p.status] || p.status}{p.reason ? ` · ${p.reason}` : ""}</span>
      {["proposed", "rolled_back"].includes(p.status) && (p.to || pairs) && <button data-testid={`stop-pkg-apply-${id}`} onClick={() => onAct(p.id, "apply")} className="px-2 h-7 bg-[#3b82f6] text-white rounded-sm">Применить</button>}
      {p.status === "applied" && <button data-testid={`stop-pkg-rollback-${id}`} onClick={() => onAct(p.id, "rollback")} className="px-2 h-7 border border-amber-500/60 text-amber-200 rounded-sm">Откатить</button>}
      {p.status === "proposed" && <button data-testid={`stop-pkg-reject-${id}`} onClick={() => onAct(p.id, "reject")} className="px-2 h-7 border border-[#262626] rounded-sm">Отклонить</button>}
    </div>
  );
};

const PairTable = ({ pp, applied }) => (
  <table className="w-full text-sm" data-testid="stopopt-pairs-table">
    <thead><tr className="text-[10px] uppercase tracking-wider text-neutral-500 text-left">
      <th className="pb-2 font-medium">Пара</th><th className="pb-2 font-medium">Сделок</th><th className="pb-2 font-medium">Без изменений · всего / 30%</th>
      <th className="pb-2 font-medium">Лучший на обучении</th><th className="pb-2 font-medium">Он · всего / 30%</th><th className="pb-2 font-medium">Итог</th>
    </tr></thead>
    <tbody>{Object.entries(pp.table).sort((a, b) => (b[1].best_all - b[1].base) - (a[1].best_all - a[1].base)).map(([sym, r]) => (
      <tr key={sym} className="border-t border-[#1a1a1a]" data-testid={`stopopt-pair-${sym}`}>
        <td className="py-1.5 text-xs">{sym}</td><td className="font-mono text-xs">{r.n}</td>
        <td className="font-mono text-xs"><span className={tone(r.base)}>{sg(r.base)}</span> / <span className={tone(r.base_test)}>{sg(r.base_test)}</span></td>
        <td className="text-xs">{r.best}</td>
        <td className="font-mono text-xs"><span className={tone(r.best_all)}>{sg(r.best_all)}</span> / <span className={tone(r.best_test)}>{sg(r.best_test)}</span></td>
        <td className="text-xs">{applied[sym] ? <span className="text-[#c084fc]">применён: {applied[sym].label}</span> : r.chosen ? <span className="text-emerald-400">предложен</span> : <span className="text-neutral-600">стоп стратегии</span>}</td>
      </tr>
    ))}</tbody>
  </table>
);

export const StopOptPanel = () => {
  const [d, setD] = useState(null);
  const [st, setSt] = useState("S1");
  const load = useCallback(() => api.get("/stopopt").then((r) => setD(r.data)), []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    if (!d?.status.running) return undefined;
    const id = setInterval(load, 4000);
    return () => clearInterval(id);
  }, [d?.status.running, load]);
  const run = async () => { try { await api.post("/stopopt/run"); toast("Подбор стопа запущен (~3–4 мин)"); setTimeout(load, 800); } catch (e) { toast.error(errMsg(e)); } };
  const act = async (pid, a) => { try { await api.post(`/stopopt/packages/${pid}/${a}`); toast(a === "apply" ? "Применено" : a === "rollback" ? "Откачено" : "Отклонено"); await load(); } catch (e) { toast.error(errMsg(e)); } };
  if (!d) return null;
  const l = d.last;
  const s = l?.strategies?.[st];
  const pk = d.packages.filter((p) => p.strategy === st);
  return (
    <Panel title="Подбор стоп-лосса · по бэктесту, отдельно для каждой стратегии" testId="stopopt-panel"
      right={<button data-testid="stopopt-run-button" disabled={d.status.running} onClick={run} className="flex items-center gap-2 h-8 px-3 text-xs rounded-sm bg-[#3b82f6] hover:bg-blue-500 text-white disabled:opacity-50">
        <ShieldHalf className="w-3.5 h-3.5" />{d.status.running ? `Прогон ${d.status.done}/${d.status.total}` : "Подобрать стоп"}</button>}>
      <div className="flex flex-wrap gap-1 mb-3" data-testid="stopopt-tabs">
        {Object.entries(d.current).map(([k, c]) => (
          <button key={k} data-testid={`stopopt-tab-${k}`} onClick={() => setSt(k)} className={`px-3 h-8 text-xs border ${st === k ? "border-[#3b82f6] text-white" : "border-[#262626] text-neutral-400"}`}>
            {k} <span className="text-neutral-500">· {c.label}</span></button>
        ))}
      </div>
      {!l ? <div className="text-sm text-neutral-500">Подбор ещё не запускался. Сравниваются: буфер за стопом +0.1…1.0 ATR и множитель расстояния ×1.25 / 1.5 / 2 (тейк на той же цене или с сохранением R:R), трейлинг стопа за последним H4 фракталом (+0.1 ATR) после +1 / 1.5 / 2R.</div> : (
        <div className="space-y-3">
          <div className="text-xs text-neutral-500 font-mono" data-testid="stopopt-last">{fmtDate(l.at)} · проверка на сделках с {fmtDate(l.split_time)}</div>
          {s && <div className="overflow-x-auto scroll-thin"><StopTable rows={s.rows} current={d.current[st]} testId="stopopt-table" /></div>}
          {s?.pairs && <div className="overflow-x-auto scroll-thin">
            <div className="text-[11px] uppercase tracking-[0.15em] text-neutral-500 mb-2 mt-2">Стоп по парам · пары с ≥20 сделками</div>
            {Object.keys(s.pairs.table).length ? <PairTable pp={s.pairs} applied={Object.fromEntries(Object.entries(d.stop_pair || {}).filter(([k]) => k.endsWith(`|${st}`)).map(([k, v]) => [k.split("|")[0], v]))} />
              : <div className="text-xs text-neutral-500">Нет пар с достаточным числом сделок</div>}
          </div>}
        </div>
      )}
      <div className="mt-4 space-y-1.5" data-testid="stopopt-packages">{pk.slice(0, 6).map((p, i) => <Pkg key={p.id} p={p} i={i} onAct={act} />)}</div>
      <p className="text-[11px] text-neutral-600 mt-3">Лучший вариант выбирается по первым 70% истории и предлагается пакетом, только если улучшил и последние 30%. Для пар с ≥20 сделками стоп подбирается отдельно и предлагается своим пакетом (фиолетовый), только если пара улучшилась и на обучении, и на последних 30%; остальные пары используют стоп стратегии. Стоп применяется к новым сигналам, трейлинг — также к уже открытым сделкам.</p>
    </Panel>
  );
};
