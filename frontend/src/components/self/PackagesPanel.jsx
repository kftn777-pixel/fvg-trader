import { Check, Undo2, X, RotateCw } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg, fmtDate } from "@/lib/api";
import { Panel, RValue } from "@/components/Primitives";

const ST = {
  proposed: ["Предложен", "text-blue-300 border-blue-500/40 bg-blue-500/10"],
  applied: ["Применён", "text-emerald-300 border-emerald-500/40 bg-emerald-500/10"],
  superseded: ["Заменён новым", "text-neutral-300 border-neutral-600"],
  rolled_back: ["Откачен", "text-amber-300 border-amber-500/40 bg-amber-500/10"],
  rejected: ["Отклонён", "text-neutral-500 border-neutral-700"],
  rejected_auto: ["Не прошёл проверку", "text-neutral-500 border-neutral-700"],
  expired: ["Устарел", "text-neutral-500 border-neutral-700"],
};

const M = ({ label, m }) => (
  <div className="font-mono text-[11px] text-neutral-400">
    <span className="text-neutral-500">{label}: </span><RValue r={m.total_r} /> · {m.n} сд. · ожид. {m.expectancy} · PF {m.pf}
  </div>
);

const Pkg = ({ p, onDone, base }) => {
  const act = async (a) => {
    try {
      await api.post(`${base}/${p.id}/${a}`);
      toast.success({ apply: "Пакет применён", rollback: "Настройки откачены к состоянию до пакета", reject: "Пакет отклонён" }[a]);
      onDone();
    } catch (e) { toast.error(errMsg(e)); }
  };
  const [lbl, cls] = ST[p.status] || [p.status, ""];
  const btn = "flex items-center gap-1.5 h-8 px-3 text-xs rounded-sm transition-colors";
  return (
    <div data-testid={`package-${p.id}`} className="border border-[#262626] p-4 space-y-2 fade-up">
      <div className="flex flex-wrap items-center gap-3">
        <span data-testid={`package-status-${p.id}`} className={`font-mono text-[10px] uppercase tracking-wider px-1.5 py-0.5 border rounded-sm ${cls}`}>{lbl}</span>
        <span className="font-mono text-xs text-neutral-400">{fmtDate(p.created_at)} · {p.trigger === "cron" ? "еженедельно" : "вручную"}</span>
        {p.applied_at && <span className="font-mono text-[11px] text-neutral-500">применён {fmtDate(p.applied_at)}</span>}
        {p.rolled_back_at && <span className="font-mono text-[11px] text-amber-500/80">откачен {fmtDate(p.rolled_back_at)}</span>}
        <div className="ml-auto flex gap-2">
          {["proposed", "rolled_back"].includes(p.status) && <button data-testid={`package-apply-${p.id}`} onClick={() => act("apply")} className={`${btn} bg-emerald-600 hover:bg-emerald-500 text-white`}>{p.status === "proposed" ? <Check className="w-3.5 h-3.5" /> : <RotateCw className="w-3.5 h-3.5" />}{p.status === "proposed" ? "Применить" : "Применить снова"}</button>}
          {p.status === "proposed" && <button data-testid={`package-reject-${p.id}`} onClick={() => act("reject")} className={`${btn} border border-[#262626] hover:border-neutral-500`}><X className="w-3.5 h-3.5" />Отклонить</button>}
          {["applied", "superseded"].includes(p.status) && <button data-testid={`package-rollback-${p.id}`} onClick={() => act("rollback")} className={`${btn} border border-amber-500/50 text-amber-300 hover:bg-amber-500/10`}><Undo2 className="w-3.5 h-3.5" />Откатить к состоянию до пакета</button>}
        </div>
      </div>
      {p.reason && <div className="text-xs text-neutral-500">{p.reason}</div>}
      {p.changes?.length > 0 && <div className="flex flex-wrap gap-2">{p.changes.map((c) => (
        <span key={c.key} className="font-mono text-[11px] border border-[#262626] px-2 py-1">{c.label}: <span className="text-neutral-500">{c.from}</span> → <span className="text-white">{c.to}</span></span>
      ))}</div>}
      {(p.blocked_added?.length > 0 || p.blocked_removed?.length > 0) && (
        <div className="text-xs space-y-1">
          {p.blocked_added?.length > 0 && <div><span className="text-red-400">Отключить:</span> <span className="font-mono">{p.blocked_added.map((x) => x.replace("|", " · ")).join(", ")}</span></div>}
          {p.blocked_removed?.length > 0 && <div><span className="text-emerald-400">Включить обратно:</span> <span className="font-mono">{p.blocked_removed.map((x) => x.replace("|", " · ")).join(", ")}</span></div>}
        </div>
      )}
      {p.metrics && (
        <div className="grid md:grid-cols-2 gap-x-6 gap-y-1 pt-1">
          <M label="Обучение · было" m={p.metrics.base.train} /><M label="Обучение · стало" m={p.metrics.cand.train} />
          <M label="Проверка · было" m={p.metrics.base.test} /><M label="Проверка · стало" m={p.metrics.cand.test} />
          {p.split_time && <div className="font-mono text-[10px] text-neutral-600 md:col-span-2">проверка out-of-sample на сделках после {fmtDate(p.split_time)} · прогонов {p.evals}</div>}
        </div>
      )}
    </div>
  );
};

export const PackagesPanel = ({ items, onDone, right, base = "/self/packages", title = "Пакеты улучшений · история и откат", note }) => (
  <Panel title={title} testId={base === "/self/packages" ? "self-packages" : "bo-packages"} right={right}>
    {items.length === 0 ? <div className="text-sm text-neutral-500">Пакетов ещё нет — запустите подбор улучшений.</div>
      : <div className="space-y-3">{items.map((p) => <Pkg key={p.id} p={p} onDone={onDone} base={base} />)}</div>}
    <p className="text-[11px] text-neutral-600 mt-3">{note || "Оптимизатор прогоняет движок по истории всех пар, подбирает параметры на первых 70% и принимает пакет, только если он лучше на последних 30% (out-of-sample, ≥30 сделок). Применение — только по вашему подтверждению. Откат возвращает параметры движка к состоянию до выбранного пакета; все более поздние пакеты тоже помечаются откаченными."}</p>
  </Panel>
);
