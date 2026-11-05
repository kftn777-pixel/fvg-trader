import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";
import { Compass, Sparkles, Play, Loader2 } from "lucide-react";
import { api, errMsg, fmtDate } from "@/lib/api";
import { Switch } from "@/components/ui/switch";

const EVERY = [1, 2, 3, 4, 6, 8, 12, 24];
const inp = "h-9 w-full bg-[#0a0a0a] border border-[#262626] px-2 font-mono text-sm outline-none focus:border-[#3b82f6]";

const Card = ({ icon: Icon, title, sub, on, onToggle, disabled, testId, children, accent }) => (
  <div data-testid={testId} className={`border bg-[#0d0d0d] p-5 space-y-4 transition-colors duration-200 ${on ? accent : "border-[#262626]"}`}>
    <div className="flex items-start gap-3">
      <Icon className={`w-5 h-5 mt-0.5 ${on ? "text-white" : "text-neutral-500"}`} />
      <div className="flex-1">
        <div className="font-semibold">{title}</div>
        <p className="text-xs text-neutral-500 mt-1 leading-relaxed">{sub}</p>
      </div>
      <Switch data-testid={`${testId}-toggle`} checked={on} disabled={disabled} onCheckedChange={onToggle} />
    </div>
    {children}
  </div>
);

const RunBtn = ({ kind, busy, onRun, testId }) => (
  <button data-testid={testId} disabled={busy} onClick={() => onRun(kind)}
    className="h-8 px-3 text-xs font-mono border border-[#262626] hover:border-[#3b82f6] hover:text-white text-neutral-300 disabled:opacity-40 flex items-center gap-1.5 transition-colors duration-200">
    {busy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Play className="w-3.5 h-3.5" />}Сводка сейчас
  </button>
);

const PaidSettings = ({ st, save }) => {
  const c = st.config;
  const [cap, setCap] = useState(c.max_cost);
  useEffect(() => { setCap(c.max_cost); }, [c.max_cost]);
  const saveCap = async () => { if (Number(cap) !== c.max_cost && !(await save({ max_cost: Number(cap) }))) setCap(c.max_cost); };
  const m = st.models.find((x) => x.id === c.model);
  return (
    <div className="grid sm:grid-cols-2 gap-3 text-xs">
      <label className="space-y-1"><span className="text-neutral-400">Модель ИИ</span>
        <select data-testid="advisor-model" value={c.model} onChange={(e) => save({ model: e.target.value })} className={inp}>
          {st.models.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
        </select>
        {m && <span className="text-[11px] text-neutral-600 font-mono">${m.in} / ${m.out} за 1М токенов (вход / ответ)</span>}
      </label>
      <label className="space-y-1"><span className="text-neutral-400">Частота ИИ-сводки</span>
        <select data-testid="advisor-every" value={c.every_h} onChange={(e) => save({ every_h: Number(e.target.value) })} className={inp}>
          {EVERY.map((h) => <option key={h} value={h}>{h === 1 ? "каждый час" : `раз в ${h} ч`}</option>)}
        </select>
      </label>
      <label className="space-y-1"><span className="text-neutral-400">Макс. стоимость одного прогноза, $</span>
        <input data-testid="advisor-max-cost" type="number" step="0.01" min="0.001" value={cap} onChange={(e) => setCap(e.target.value)}
          onBlur={saveCap} className={inp} />
        <span className="text-[11px] text-neutral-600">Дороже — ИИ-сводка пропускается{st.platform_cap != null ? ` · потолок платформы $${st.platform_cap}` : ""}</span>
      </label>
      <div className="space-y-2 pt-5">
        {[["calendar", "Экономический календарь"], ["headlines", "Заголовки новостей"]].map(([k, t]) => (
          <label key={k} className="flex items-center gap-2 text-neutral-300"><Switch data-testid={`advisor-${k}`} checked={c[k]} onCheckedChange={(v) => save({ [k]: v })} />{t}</label>
        ))}
      </div>
    </div>
  );
};

const Buy = ({ st }) => (
  <div data-testid="advisor-buy" className="border border-[#eab308]/30 bg-[#eab308]/5 p-3 text-xs text-neutral-300 flex flex-wrap items-center gap-3">
    <span>{st.access.until ? `Подписка на ИИ-советника закончилась ${fmtDate(st.access.until)}.` : "ИИ-советник подключается отдельно от основной подписки."} <b className="text-white font-mono">${st.price_usd}</b> или <b className="text-white font-mono">{st.stars} ⭐</b> за 30 дней.</span>
    <Link to="/billing#advisor" data-testid="advisor-buy-link" className="ml-auto h-8 px-3 bg-[#eab308] text-black font-semibold flex items-center hover:bg-yellow-400 transition-colors duration-200">Подключить</Link>
  </div>
);

export const AdvisorControls = ({ st, setSt }) => {
  const c = st.config;
  const save = async (patch) => {
    try { setSt((await api.put("/advisor/config", patch)).data); return true; } catch (e) { toast.error(errMsg(e)); return false; }
  };
  const runNow = async (kind) => {
    try {
      await api.post("/advisor/run", { kind });
      setSt({ ...st, running: true });
      toast("Готовим сводку — обычно 20–60 с");
    } catch (e) { toast.error(errMsg(e)); }
  };
  const paidOk = st.access.paid;
  return (
    <div className="grid lg:grid-cols-2 gap-4 items-start">
      <Card testId="advisor-free" icon={Compass} title="Советник · бесплатный" on={c.free_on} onToggle={(v) => save({ free_on: v })} accent="border-[#3b82f6]/60"
        sub="Алгоритм без ИИ: структура W/D/H4 (фракталы, FVG), импульс, история пары и стратегии, экономический календарь. Каждый час при открытых сделках MT5.">
        <div className="flex items-center gap-3"><RunBtn kind="free" busy={st.running} onRun={runNow} testId="advisor-run-free" /><span className="text-[11px] text-neutral-600">бесплатно, без расхода ключа</span></div>
      </Card>
      <Card testId="advisor-paid" icon={Sparkles} title="ИИ-советник · платный" on={c.paid_on} disabled={!paidOk && !c.paid_on} onToggle={(v) => save({ paid_on: v })} accent="border-[#eab308]/60"
        sub="Модель ИИ разбирает каждую позицию с учётом рынка, истории, календаря и свежих заголовков новостей: рекомендация и 2–3 сценария на 4 часа.">
        {paidOk ? <PaidSettings st={st} save={save} /> : <Buy st={st} />}
        {paidOk && (
          <div className="flex flex-wrap items-center gap-3">
            <RunBtn kind="paid" busy={st.running} onRun={runNow} testId="advisor-run-paid" />
            {!st.access.admin && st.access.until && <span className="text-[11px] text-neutral-500">подключён до {fmtDate(st.access.until)}</span>}
            {st.cost_today != null && <span data-testid="advisor-cost" className="text-[11px] font-mono text-neutral-400 ml-auto">расход ≈ ${st.cost_today.toFixed(3)} сегодня · ${st.cost_30d.toFixed(2)} за 30 дн</span>}
          </div>
        )}
      </Card>
      <label className="flex items-center gap-2 text-xs text-neutral-400 lg:col-span-2">
        <Switch data-testid="advisor-tg" checked={c.tg} onCheckedChange={(v) => save({ tg: v })} />Дублировать сводки и вечернее сравнение (21:00 МСК, Пн–Пт) в Telegram
      </label>
    </div>
  );
};
