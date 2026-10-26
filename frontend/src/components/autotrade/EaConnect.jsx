import { AlertTriangle, Check, Send } from "lucide-react";
import { fmtDate } from "@/lib/api";
import { Panel } from "@/components/Primitives";

const HINTS = [
  "адрес приложения не добавлен в «Разрешить WebRequest» (Сервис → Настройки → Советники)",
  "в терминале выключена «Алготорговля» (кнопка на верхней панели MT5)",
  "в советнике адрес preview, а не рабочего приложения — скачайте советник в рабочей версии",
  "советник не скомпилирован: откройте .mq5 в MetaEditor и нажмите «Компилировать» (F7)",
  "советник не стоит на графике или терминал закрыт",
];
const KIND = { demo: ["ДЕМО", "text-emerald-300 border-emerald-500/50"], real: ["РЕАЛЬНЫЙ", "text-red-300 border-red-500/60"],
  contest: ["КОНКУРС", "text-amber-300 border-amber-500/50"] };
const money = (x) => (x == null ? "—" : Number(x).toLocaleString("ru-RU", { minimumFractionDigits: 2, maximumFractionDigits: 2 }));

const Warn = ({ children, testId, tone = "amber" }) => (
  <div data-testid={testId} className={`flex items-start gap-2 text-xs mt-2 ${tone === "red" ? "text-red-300" : "text-amber-300"}`}>
    <AlertTriangle className="w-3.5 h-3.5 mt-0.5 shrink-0" />{children}
  </div>
);

const Status = ({ ea }) => {
  const [k, kc] = KIND[ea.mode] || ["тип неизвестен", "text-neutral-400 border-[#262626]"];
  return (
    <div data-testid="at-ea-status" className={`border p-4 ${ea.mode === "real" ? "border-red-500/60 bg-red-500/5" : ea.online ? "border-emerald-500/50 bg-emerald-500/5" : "border-[#262626]"}`}>
      <div className="flex items-center justify-between gap-2">
        <div data-testid="at-ea-online" className={`font-display text-xl font-bold ${ea.online ? "text-emerald-400" : "text-neutral-400"}`}>{ea.online ? "на связи" : "нет связи"}</div>
        {ea.at && <span data-testid="at-ea-kind" className={`text-[11px] font-semibold tracking-wider border px-2 py-0.5 ${kc}`}>{k}</span>}
      </div>
      <div className="font-mono text-xs text-neutral-500 mt-2 space-y-0.5">
        <div data-testid="at-ea-last-poll">последний опрос: {ea.at ? fmtDate(ea.at) : "ещё не было"}</div>
        <div data-testid="at-ea-account">счёт {ea.account || "—"}{ea.server ? ` · ${ea.server}` : ""}</div>
        <div data-testid="at-ea-balance">баланс {money(ea.balance)} · средства {money(ea.equity)} {ea.currency || ""}</div>
      </div>
      {ea.mode === "real" && <Warn tone="red" testId="at-real-warning">Это РЕАЛЬНЫЙ счёт — проверку проводите на демо-счёте Bybit.</Warn>}
      {ea.outdated && <Warn testId="at-ea-outdated">Советник старой версии — скачайте и скомпилируйте заново.</Warn>}
      {ea.algo === 0 && <Warn testId="at-ea-algo-off">В терминале выключена «Алготорговля» — ордера не откроются.</Warn>}
      {ea.dd_halt && <Warn tone="red">Дневной лимит убытка достигнут — новые входы заблокированы.</Warn>}
    </div>
  );
};

const Problems = ({ ea, errors }) => (
  <div className="mt-4 space-y-3">
    {!ea.online && (
      <div data-testid="at-hints">
        <div className="text-xs text-neutral-400 mb-1">{ea.at ? "Связь пропала. Частые причины:" : "Советник ещё ни разу не выходил на связь. Частые причины:"}</div>
        <ul className="text-xs text-neutral-500 space-y-0.5 list-disc pl-5">{HINTS.map((h) => <li key={h}>{h}</li>)}</ul>
        <div className="text-[11px] text-neutral-600 mt-1">Статус и последняя ошибка также видны на графике в MT5 (левый верхний угол).</div>
      </div>
    )}
    {errors.length > 0 && (
      <div data-testid="at-errors">
        <div className="text-xs text-neutral-400 mb-1">Ошибки от советника</div>
        <ul className="space-y-1">{errors.map((e, i) => (
          <li key={i} data-testid={`at-error-${i}`} className="text-xs text-red-300"><span className="font-mono text-neutral-500">{fmtDate(e.at)} · {e.symbol}</span> — {e.text}</li>
        ))}</ul>
      </div>
    )}
  </div>
);

export const Checklist = ({ steps, onCancel }) => (
  <ol className="space-y-2" data-testid="at-checklist">
    {steps.map((s, i) => (
      <li key={s.key} data-testid={`at-step-${s.key}`} data-ok={s.ok ? "true" : "false"} className={`text-sm ${s.ok ? "text-emerald-300" : "text-neutral-400"}`}>
        <div className="flex items-center gap-3">
          <span className={`w-6 h-6 shrink-0 flex items-center justify-center border font-mono text-xs transition-colors duration-300 ${s.ok ? "border-emerald-500 bg-emerald-500/15" : "border-[#333]"}`}>
            {s.ok ? <Check className="w-3.5 h-3.5" /> : i + 1}</span>
          <span className="flex-1">{s.label}</span>
          {s.action && onCancel && <button data-testid={`at-step-${s.key}-action`} onClick={() => onCancel(s.action)}
            className="h-7 px-2.5 text-xs border border-[#3b82f6]/60 text-sky-300 hover:border-sky-400 transition-colors">Снять из приложения</button>}
        </div>
        {s.hint && <p data-testid={`at-step-${s.key}-hint`} className="ml-9 mt-1 text-xs text-amber-300/90">{s.hint}</p>}
      </li>
    ))}
  </ol>
);

export const TestOrder = ({ d, testSym, setTestSym, onTest, onEnable }) => (
  <div className="flex items-end gap-2 flex-wrap">
    <label className="flex flex-col gap-1 text-xs text-neutral-500">Тестовый ордер (лимитка BUY на 3% ниже цены)
      <input data-testid="at-test-symbol" value={testSym} onChange={(e) => setTestSym(e.target.value.toUpperCase())} className="w-32 h-9 bg-[#0e0e0e] border border-[#262626] px-2 font-mono text-sm text-white outline-none focus:border-[#3b82f6]" />
    </label>
    <button data-testid="at-test-button" onClick={onTest} className="flex items-center gap-2 h-9 px-3 text-sm border border-[#262626] hover:border-neutral-500"><Send className="w-4 h-4" />Тестовый ордер</button>
    {d.ready && !d.config.enabled && <button data-testid="at-enable-semi" onClick={onEnable} className="h-9 px-3 text-sm bg-emerald-600 hover:bg-emerald-500 text-white font-semibold">Включить полуавтомат</button>}
  </div>
);

export const EaConnect = ({ d, testSym, setTestSym, onTest, onEnable, onCancel }) => (
  <Panel title="Подключение EA" testId="at-connect">
    <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
      <div><Status ea={d.ea} /><Problems ea={d.ea} errors={d.errors} /></div>
      <div className="space-y-4">
        <Checklist steps={d.checklist} onCancel={onCancel} />
        <TestOrder d={d} testSym={testSym} setTestSym={setTestSym} onTest={onTest} onEnable={onEnable} />
        <p className="text-[11px] text-neutral-600">Тестовый ордер уходит в терминал, даже если автоторговля выключена. Когда он появится в MT5, снимите его кнопкой «Снять из приложения» в пункте 4 или крестиком ✕ в таблице «Ордера» внизу этой страницы (не в MT5) — так проверяется команда из приложения.</p>
      </div>
    </div>
  </Panel>
);
