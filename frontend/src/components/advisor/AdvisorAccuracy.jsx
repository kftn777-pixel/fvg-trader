import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Send } from "lucide-react";
import { api, errMsg } from "@/lib/api";
import { Panel } from "@/components/Primitives";

const pct = (v) => (v == null ? "—" : `${v}%`);

const Duel = ({ title, a, testId }) => {
  const f = a.free, p = a.paid;
  const lead = f.dir_pct != null && p.dir_pct != null ? p.dir_pct - f.dir_pct : null;
  return (
    <div data-testid={testId} className="border border-[#262626] bg-[#0a0a0a] p-4 space-y-3">
      <div className="text-xs text-neutral-400">{title}</div>
      <div className="grid grid-cols-[1fr_auto_auto] gap-x-4 gap-y-1.5 font-mono text-xs">
        <span /><span className="text-[#eab308]">ИИ</span><span className="text-[#3b82f6]">бесплатный</span>
        <span className="text-neutral-500">Направление за 4 ч</span><b className="text-white" data-testid={`${testId}-paid-dir`}>{pct(p.dir_pct)}</b><b className="text-white" data-testid={`${testId}-free-dir`}>{pct(f.dir_pct)}</b>
        <span className="text-neutral-500">Цель раньше отмены</span><span>{pct(p.hit_pct)}</span><span>{pct(f.hit_pct)}</span>
        <span className="text-neutral-500">Проверено / ждут</span><span>{p.n} / {p.pending}</span><span>{f.n} / {f.pending}</span>
      </div>
      {lead != null && <div className="text-[11px] text-neutral-400">{lead === 0 ? "Ничья" : lead > 0 ? `ИИ точнее на ${lead} п.п.` : `Бесплатный точнее на ${-lead} п.п.`}
        {a.same.free.n > 0 && ` · на одних и тех же часах (n=${a.same.free.n}): ИИ ${pct(a.same.paid.dir_pct)} vs ${pct(a.same.free.dir_pct)}`}</div>}
    </div>
  );
};

export const AdvisorAccuracy = ({ tick, tg }) => {
  const [d, setD] = useState(null);
  const [busy, setBusy] = useState(false);
  const load = () => api.get("/advisor/accuracy").then((r) => setD(r.data));
  useEffect(() => { load(); }, [tick]);
  const send = async () => {
    setBusy(true);
    try { await api.post("/advisor/daily"); toast.success(tg ? "Сравнение за сегодня сохранено и отправлено в Telegram" : "Сравнение за сегодня сохранено"); load(); } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  return (
    <Panel title="Точность прогнозов: ИИ против бесплатного" testId="advisor-accuracy"
      right={<button data-testid="advisor-daily-send" disabled={busy} onClick={send} className="h-8 px-3 text-xs font-mono border border-[#262626] hover:border-[#3b82f6] flex items-center gap-1.5 disabled:opacity-40"><Send className="w-3.5 h-3.5" />Сравнить сейчас</button>}>
      <p className="text-xs text-neutral-500 mb-4">Главный сценарий каждой сводки проверяется по реальным котировкам через 4 часа: верно ли направление и дошла ли цена до цели раньше уровня отмены. Итог дня — в 21:00 МСК (Пн–Пт).</p>
      {!d ? <div className="font-mono text-xs text-neutral-500 animate-pulse">загрузка…</div> : (
        <div className="space-y-4">
          <div className="grid md:grid-cols-2 gap-3"><Duel title="Сегодня" a={d.today} testId="advisor-acc-today" /><Duel title="7 дней" a={d.week} testId="advisor-acc-week" /></div>
          {d.days.length > 0 && (
            <table className="w-full text-xs font-mono" data-testid="advisor-acc-days">
              <thead><tr className="text-neutral-500 text-left"><th className="py-1 font-normal">День</th><th className="font-normal">ИИ: направление / цель</th><th className="font-normal">Бесплатный: направление / цель</th><th className="font-normal text-right">Расход ИИ</th></tr></thead>
              <tbody>{d.days.map((x) => (
                <tr key={x.day} className="border-t border-[#1a1a1a]"><td className="py-1.5 text-neutral-400">{x.day.slice(8, 10)}.{x.day.slice(5, 7)}</td>
                  <td>{pct(x.paid.dir_pct)} / {pct(x.paid.hit_pct)} <span className="text-neutral-600">n={x.paid.n}</span></td>
                  <td>{pct(x.free.dir_pct)} / {pct(x.free.hit_pct)} <span className="text-neutral-600">n={x.free.n}</span></td>
                  <td className="text-right text-neutral-400">{x.cost != null ? `$${x.cost.toFixed(3)}` : "—"}</td></tr>
              ))}</tbody>
            </table>
          )}
        </div>
      )}
    </Panel>
  );
};
