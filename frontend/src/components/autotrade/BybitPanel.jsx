import { useEffect, useState } from "react";
import { AlertTriangle, PlugZap, Save } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg, fmtDate } from "@/lib/api";
import { Panel } from "@/components/Primitives";
import { Checklist, TestOrder } from "@/components/autotrade/EaConnect";

const inp = "h-9 bg-[#0e0e0e] border border-[#262626] px-2 font-mono text-xs text-white outline-none focus:border-[#3b82f6]";
const money = (x) => (x == null ? "—" : Number(x).toLocaleString("ru-RU", { minimumFractionDigits: 2, maximumFractionDigits: 2 }));
const PROXY_CMD = "sudo apt update && sudo apt install -y tinyproxy && sudo sed -i 's/^Allow /#Allow /' /etc/tinyproxy/tinyproxy.conf && echo \"BasicAuth fvg ВАШ_ПАРОЛЬ\" | sudo tee -a /etc/tinyproxy/tinyproxy.conf && sudo systemctl restart tinyproxy";

const Status = ({ b }) => {
  const st = b.state || {};
  return (
    <div data-testid="bb-status" className={`border p-4 ${st.online ? "border-emerald-500/50 bg-emerald-500/5" : "border-[#262626]"}`}>
      <div className="flex items-center justify-between gap-2">
        <div data-testid="bb-online" className={`font-display text-xl font-bold ${st.online ? "text-emerald-400" : "text-neutral-400"}`}>{st.online ? "на связи" : "нет связи"}</div>
        <span data-testid="bb-env" className="text-[11px] font-semibold tracking-wider border px-2 py-0.5 text-emerald-300 border-emerald-500/50">{b.env === "demo" ? "ДЕМО" : "РЕАЛЬНЫЙ"}</span>
      </div>
      <div className="font-mono text-xs text-neutral-500 mt-2 space-y-0.5">
        <div data-testid="bb-last-sync">последняя синхронизация: {st.at ? fmtDate(st.at) : "ещё не было"}</div>
        <div data-testid="bb-balance">баланс {money(st.balance)} · средства {money(st.equity)} · свободно {money(st.available)} USDT</div>
      </div>
      {st.dd_halt && <div data-testid="bb-dd-halt" className="flex items-start gap-2 text-xs mt-2 text-red-300"><AlertTriangle className="w-3.5 h-3.5 mt-0.5 shrink-0" />Дневной стоп достигнут — новые входы заблокированы до завтра (МСК).</div>}
      {st.margin_error && <div data-testid="bb-margin-error" className="flex items-start gap-2 text-xs mt-2 text-amber-300"><AlertTriangle className="w-3.5 h-3.5 mt-0.5 shrink-0" />{st.margin_error}</div>}
      {st.error && <div data-testid="bb-error" className="flex items-start gap-2 text-xs mt-2 text-red-300"><AlertTriangle className="w-3.5 h-3.5 mt-0.5 shrink-0" />{st.error}</div>}
    </div>
  );
};

const Form = ({ b, onSaved }) => {
  const [f, setF] = useState({ key: "", secret: "", proxy: b.proxy, margin: b.margin, leverage: b.leverage });
  useEffect(() => setF((x) => ({ ...x, proxy: b.proxy, margin: b.margin, leverage: b.leverage })), [b.proxy, b.margin, b.leverage]);
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  const save = async () => {
    const leverage = Math.min(100, Math.max(1, Math.round(Number(f.leverage) || 1)));
    try {
      await api.put("/autotrade/bybit", { ...f, leverage });
      setF((x) => ({ ...x, key: "", secret: "", leverage }));
      toast.success(leverage !== Number(f.leverage) ? `Настройки Bybit сохранены · плечо ограничено до ${leverage}` : "Настройки Bybit сохранены");
      onSaved();
    } catch (e) { toast.error(errMsg(e)); }
  };
  return (
    <div className="space-y-2" data-testid="bb-form">
      <div className="grid sm:grid-cols-2 gap-2">
        <input data-testid="bb-key" value={f.key} onChange={set("key")} placeholder={b.key ? `API-ключ сохранён (${b.key})` : "API-ключ (Demo Trading)"} className={inp} />
        <input data-testid="bb-secret" type="password" value={f.secret} onChange={set("secret")} placeholder={b.has_secret ? "секрет сохранён" : "API-секрет"} className={inp} />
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
      <li>Сохраните ключ, секрет и прокси, нажмите «Проверить подключение», затем «Тестовый ордер» и снимите его крестиком в таблице.</li>
    </ol>
  </details>
);

export const BybitPanel = ({ d, testSym, setTestSym, onTest, onEnable, reload }) => {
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
          <Status b={d.bybit} />
          <Form b={d.bybit} onSaved={reload} />
          <button data-testid="bb-check" disabled={busy} onClick={check} className="flex items-center gap-1.5 h-9 px-3 text-xs border border-[#262626] hover:border-neutral-500 disabled:opacity-40"><PlugZap className="w-3.5 h-3.5" />{busy ? "Проверка…" : "Проверить подключение"}</button>
          {r && <Mapping r={r} />}
        </div>
        <div className="space-y-4">
          <Checklist steps={d.checklist} />
          <TestOrder d={d} testSym={testSym} setTestSym={setTestSym} onTest={onTest} onEnable={onEnable} />
          <p className="text-[11px] text-neutral-600">Индексы торгуются через ETF (US500 → SPY, NAS100 → QQQ, US30 → DIA, US2000 → IWM): вход, SL и TP пересчитываются пропорционально цене. Инструменты без аналога пропускаются с пометкой в журнале. Ордера ставит сервер раз в 15 с — компьютер может быть выключен.</p>
          <Help />
        </div>
      </div>
    </Panel>
  );
};
