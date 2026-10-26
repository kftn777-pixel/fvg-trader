import { useEffect, useState } from "react";
import { AlertTriangle, PlugZap, Save, ShieldAlert } from "lucide-react";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { toast } from "sonner";
import { api, errMsg, fmtDate } from "@/lib/api";
import { Panel } from "@/components/Primitives";
import { Checklist, TestOrder } from "@/components/autotrade/EaConnect";
import { BybitDiag } from "@/components/autotrade/BybitDiag";

const inp = "h-9 bg-[#0e0e0e] border border-[#262626] px-2 font-mono text-xs text-white outline-none focus:border-[#3b82f6]";
const money = (x) => (x == null ? "—" : Number(x).toLocaleString("ru-RU", { minimumFractionDigits: 2, maximumFractionDigits: 2 }));
const PROXY_CMD = "sudo apt update && sudo apt install -y tinyproxy && sudo sed -i 's/^Allow /#Allow /' /etc/tinyproxy/tinyproxy.conf && echo \"BasicAuth fvg ВАШ_ПАРОЛЬ\" | sudo tee -a /etc/tinyproxy/tinyproxy.conf && sudo systemctl restart tinyproxy && (sudo ufw allow 8888/tcp || true)";

const Status = ({ b }) => {
  const st = b.state || {};
  return (
    <div data-testid="bb-status" className={`border p-4 ${st.online ? "border-emerald-500/50 bg-emerald-500/5" : "border-[#262626]"}`}>
      <div className="flex items-center justify-between gap-2">
        <div data-testid="bb-online" className={`font-display text-xl font-bold ${st.online ? "text-emerald-400" : "text-neutral-400"}`}>{st.online ? "на связи" : "нет связи"}</div>
        <span data-testid="bb-env" className={`text-[11px] font-semibold tracking-wider border px-2 py-0.5 ${b.env === "demo" ? "text-emerald-300 border-emerald-500/50" : "text-red-300 border-red-500/60"}`}>{b.env === "demo" ? "ДЕМО" : "РЕАЛЬНЫЙ"}</span>
      </div>
      <div className="font-mono text-xs text-neutral-500 mt-2 space-y-0.5">
        <div data-testid="bb-last-sync">последняя синхронизация: {st.at ? fmtDate(st.at) : "ещё не было"}</div>
        <div data-testid="bb-balance">баланс {money(st.balance)} · средства {money(st.equity)} · свободно {money(st.available)} USDT</div>
      </div>
      {b.env === "real" && <div data-testid="bb-real-status" className="flex items-start gap-2 text-xs mt-2 text-red-300"><ShieldAlert className="w-3.5 h-3.5 mt-0.5 shrink-0" />
        {b.real_ok ? "Реальные деньги. Первый ордер подтверждён — дальше ордера идут автоматически." : "Реальные деньги. Первый ордер будет ждать подтверждения в приложении и Telegram."}</div>}
      {st.dd_halt && <div data-testid="bb-dd-halt" className="flex items-start gap-2 text-xs mt-2 text-red-300"><AlertTriangle className="w-3.5 h-3.5 mt-0.5 shrink-0" />Дневной стоп достигнут — новые входы заблокированы до завтра (МСК).</div>}
      {st.margin_error && <div data-testid="bb-margin-error" className="flex items-start gap-2 text-xs mt-2 text-amber-300"><AlertTriangle className="w-3.5 h-3.5 mt-0.5 shrink-0" />{st.margin_error}</div>}
      {st.error && <div data-testid="bb-error" className="flex items-start gap-2 text-xs mt-2 text-red-300"><AlertTriangle className="w-3.5 h-3.5 mt-0.5 shrink-0" />{st.error}</div>}
    </div>
  );
};

const REAL_WORD = "РЕАЛЬНЫЙ";

const RealDialog = ({ open, setOpen, onGo }) => {
  const [word, setWord] = useState("");
  useEffect(() => { if (open) setWord(""); }, [open]);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent data-testid="bb-real-dialog" className="bg-[#111111] border border-red-500/50 text-white">
        <DialogHeader>
          <DialogTitle className="text-red-300">Переключить на РЕАЛЬНЫЙ счёт Bybit?</DialogTitle>
          <DialogDescription className="text-neutral-400">Ордера пойдут на реальные деньги по тем же правилам, что и на демо.</DialogDescription>
        </DialogHeader>
        <ul className="text-xs text-neutral-300 list-disc pl-5 space-y-1">
          <li>Нужен отдельный API-ключ реального счёта (Bybit → API, права «Контракты: чтение и запись», без вывода средств).</li>
          <li>Первый ордер не уйдёт сам — он будет ждать кнопки «Подтвердить» в приложении или в Telegram.</li>
          <li>Риск на сделку, лимит открытых и дневной стоп действуют так же — проверьте их перед включением.</li>
        </ul>
        <label className="flex flex-col gap-1 text-xs text-neutral-500">Для подтверждения введите слово {REAL_WORD}
          <input data-testid="bb-real-word" value={word} onChange={(e) => setWord(e.target.value)} placeholder={REAL_WORD} className={`${inp} w-full`} autoFocus />
        </label>
        <DialogFooter className="gap-2">
          <button data-testid="bb-real-cancel" onClick={() => setOpen(false)} className="h-9 px-3 text-xs border border-[#262626] hover:border-neutral-500">Отмена</button>
          <button data-testid="bb-real-confirm" disabled={word.trim().toUpperCase() !== REAL_WORD} onClick={() => onGo(word)}
            className="h-9 px-3 text-xs bg-red-600 hover:bg-red-500 text-white font-semibold disabled:opacity-40">Переключить на реальный</button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
};

const EnvSwitch = ({ b, reload }) => {
  const [open, setOpen] = useState(false);
  const go = async (env, confirm = "") => {
    try {
      await api.post("/autotrade/bybit/env", { env, confirm });
      toast.success(env === "real" ? "Включён РЕАЛЬНЫЙ счёт Bybit — первый ордер потребует подтверждения" : "Включён демо-счёт Bybit");
      setOpen(false);
      reload();
    } catch (e) { toast.error(errMsg(e)); }
  };
  return (
    <div className="flex items-center gap-2" data-testid="bb-env-switch">
      <span className="text-xs text-neutral-500">Счёт</span>
      {[["demo", "Демо"], ["real", "Реальный"]].map(([k, l]) => (
        <button key={k} data-testid={`bb-env-${k}`} onClick={() => k !== b.env && (k === "real" ? setOpen(true) : go("demo"))}
          className={`h-8 px-3 text-xs border transition-colors ${b.env === k ? (k === "real" ? "border-red-500 bg-red-500/15 text-red-200" : "border-emerald-500 bg-emerald-500/10 text-emerald-200") : "border-[#262626] text-neutral-400 hover:border-neutral-500"}`}>{l}</button>
      ))}
      <RealDialog open={open} setOpen={setOpen} onGo={(w) => go("real", w)} />
    </div>
  );
};

const Form = ({ b, onSaved }) => {
  const [keyEnv, setKeyEnv] = useState(b.env);
  useEffect(() => setKeyEnv(b.env), [b.env]);
  const saved = b.keys?.[keyEnv] || {};
  const [f, setF] = useState({ key: "", secret: "", proxy: b.proxy, margin: b.margin, leverage: b.leverage });
  useEffect(() => setF((x) => ({ ...x, proxy: b.proxy, margin: b.margin, leverage: b.leverage })), [b.proxy, b.margin, b.leverage]);
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  const save = async () => {
    const leverage = Math.min(100, Math.max(1, Math.round(Number(f.leverage) || 1)));
    try {
      await api.put("/autotrade/bybit", { ...f, leverage, key_env: keyEnv });
      setF((x) => ({ ...x, key: "", secret: "", leverage }));
      toast.success(leverage !== Number(f.leverage) ? `Настройки Bybit сохранены · плечо ограничено до ${leverage}` : "Настройки Bybit сохранены");
      onSaved();
    } catch (e) { toast.error(errMsg(e)); }
  };
  return (
    <div className="space-y-2" data-testid="bb-form">
      <div className="flex items-center gap-2 text-xs text-neutral-500">Ключи для
        <select data-testid="bb-key-env" value={keyEnv} onChange={(e) => setKeyEnv(e.target.value)} className={`${inp} w-36`}>
          <option value="demo">демо-счёта</option><option value="real">реального счёта</option></select>
      </div>
      <div className="grid sm:grid-cols-2 gap-2">
        <input data-testid="bb-key" value={f.key} onChange={set("key")} placeholder={saved.key ? `API-ключ сохранён (${saved.key})` : keyEnv === "demo" ? "API-ключ (Demo Trading)" : "API-ключ реального счёта"} className={inp} />
        <input data-testid="bb-secret" type="password" value={f.secret} onChange={set("secret")} placeholder={saved.has_secret ? "секрет сохранён" : "API-секрет"} className={inp} />
      </div>
      <input data-testid="bb-proxy" value={f.proxy} onChange={set("proxy")} placeholder="прокси: http://fvg:пароль@IP-VPS:8888 или socks5://логин:пароль@IP:1080" className={`${inp} w-full`} />
      <div className="flex flex-wrap items-end gap-3">
        <label className="flex flex-col gap-1 text-xs text-neutral-500">Маржа
          <select data-testid="bb-margin" value={f.margin} onChange={set("margin")} className={`${inp} w-36`}><option value="cross">кросс</option><option value="isolated">изолированная</option></select>
        </label>
        <label className="flex flex-col gap-1 text-xs text-neutral-500">Плечо
          <input data-testid="bb-leverage" type="number" min="1" max="100" step="1" value={f.leverage} onChange={set("leverage")} className={`${inp} w-20`} />
        </label>
        <button data-testid="bb-save" onClick={save} className="flex items-center gap-1.5 h-9 px-3 text-xs bg-[#3b82f6] hover:bg-blue-500 text-white"><Save className="w-3.5 h-3.5" />Сохранить</button>
      </div>
      <p className="text-[11px] text-neutral-600">Режим маржи применяется на Bybit при первом успешном подключении. Ключ и секрет хранятся только на сервере этой установки, в браузер и при синхронизации не передаются. Объём сделки считается от риска на сделку (% средств USDT); плечо не больше допустимого для инструмента.</p>
    </div>
  );
};

const Mapping = ({ r }) => (
  <div data-testid="bb-check-result" className="space-y-2 text-xs">
    {r.error ? <div className="text-red-300" data-testid="bb-check-error">{r.error}</div>
      : <div className="text-emerald-300">Подключение работает · баланс {money(r.balance)} USDT · фьючерсов TradFi: {r.instruments}</div>}
    {r.margin_error && <div className="text-amber-300" data-testid="bb-check-margin">{r.margin_error}</div>}
    {r.mapping && (
      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-x-4 gap-y-0.5 font-mono max-h-56 overflow-y-auto scroll-thin" data-testid="bb-mapping">
        {r.mapping.map((m) => (
          <div key={m.base} className={m.bybit ? "text-neutral-300" : "text-neutral-600"}>{m.base} → {m.bybit || "нет аналога"}</div>
        ))}
      </div>
    )}
  </div>
);

const Help = () => (
  <details className="text-xs text-neutral-400" data-testid="bb-help">
    <summary className="cursor-pointer text-neutral-300 hover:text-white">Как подключить: прокси-VPS и демо-ключ</summary>
    <ol className="list-decimal pl-5 mt-2 space-y-1">
      <li>Bybit блокирует страну сервера приложения, поэтому запросы идут через ваш прокси. Арендуйте VPS с Ubuntu в стране, где Bybit доступен (≈3–5 $/мес).</li>
      <li>На VPS выполните одну команду (замените пароль): <code className="block mt-1 p-2 bg-[#0e0e0e] border border-[#1f1f1f] text-sky-300 select-all break-all" data-testid="bb-proxy-cmd">{PROXY_CMD}</code></li>
      <li>Адрес прокси: <code className="text-sky-300">http://fvg:ВАШ_ПАРОЛЬ@IP-VPS:8888</code>. Если у VPS есть файрвол, откройте порт 8888.</li>
      <li>Bybit → переключитесь в Demo Trading → аватар → API → «Системный ключ»: права «Чтение и запись» для контрактов (ордера, позиции), без вывода средств. Можно ограничить ключ IP-адресом VPS.</li>
      <li>Для акций, золота и нефти один раз откройте сделку на демо в веб-версии и примите условия торговли (Bybit требует согласие).</li>
      <li>Сохраните ключ, секрет и прокси, нажмите «Проверить подключение», затем «Тестовый ордер» и снимите его кнопкой «Снять из приложения» в чек-листе или крестиком ✕ в таблице «Ордера» внизу страницы (не на сайте Bybit).</li>
    </ol>
  </details>
);

export const ConfirmBanner = ({ orders, reload }) => {
  const o = orders.find((x) => x.status === "confirm");
  if (!o) return null;
  const act = async (ok) => {
    try {
      await api.post(`/autotrade/confirm/${o.oid}`, { ok });
      toast.success(ok ? "Подтверждено — ордер уйдёт на реальный счёт в течение 15 с" : "Ордер отклонён");
      reload();
    } catch (e) { toast.error(errMsg(e)); }
  };
  return (
    <div data-testid="at-confirm-banner" className="border border-red-500/60 bg-red-500/10 p-4 flex flex-wrap items-center justify-between gap-3">
      <div className="text-sm text-red-100">
        <div className="font-semibold flex items-center gap-2"><ShieldAlert className="w-4 h-4" />Первый ордер на РЕАЛЬНОМ счёте ждёт подтверждения</div>
        <div className="font-mono text-xs text-red-200/80 mt-1" data-testid="at-confirm-details">{o.symbol} {o.direction?.toUpperCase()} · {o.type === "limit" ? "лимит" : "рынок"} · вход {o.entry} · SL {o.sl} · TP {o.tp} · {fmtDate(o.created_at)}</div>
      </div>
      <div className="flex gap-2">
        <button data-testid="at-confirm-ok" onClick={() => act(true)} className="h-9 px-4 text-sm bg-red-600 hover:bg-red-500 text-white font-semibold">Подтвердить</button>
        <button data-testid="at-confirm-no" onClick={() => act(false)} className="h-9 px-4 text-sm border border-[#333] hover:border-neutral-400 text-neutral-200">Отклонить</button>
      </div>
    </div>
  );
};

export const BybitPanel = ({ d, testSym, setTestSym, onTest, onEnable, reload, onCancel }) => {
  const [r, setR] = useState(null);
  const [busy, setBusy] = useState(false);
  const check = async () => {
    setBusy(true);
    try { const x = await api.post("/autotrade/bybit/check"); setR(x.data); reload(); } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  return (
    <Panel title="Подключение API Bybit · фьючерсы TradFi (USDT)" testId="bb-connect">
      <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
        <div className="space-y-4">
          <EnvSwitch b={d.bybit} reload={reload} />
          <Status b={d.bybit} />
          <Form b={d.bybit} onSaved={reload} />
          <button data-testid="bb-check" disabled={busy} onClick={check} className="flex items-center gap-1.5 h-9 px-3 text-xs border border-[#262626] hover:border-neutral-500 disabled:opacity-40"><PlugZap className="w-3.5 h-3.5" />{busy ? "Проверка…" : "Проверить подключение"}</button>
          {r && <Mapping r={r} />}
          <BybitDiag />
        </div>
        <div className="space-y-4">
          <Checklist steps={d.checklist} onCancel={onCancel} />
          <TestOrder d={d} testSym={testSym} setTestSym={setTestSym} onTest={onTest} onEnable={onEnable} />
          <p className="text-[11px] text-neutral-600">Индексы торгуются через ETF (US500 → SPY, NAS100 → QQQ, US30 → DIA, US2000 → IWM): вход, SL и TP пересчитываются пропорционально цене. Инструменты без аналога пропускаются с пометкой в журнале. Ордера ставит сервер раз в 15 с — компьютер может быть выключен.</p>
          <Help />
        </div>
      </div>
    </Panel>
  );
};
