import { useEffect, useState } from "react";
import { toast } from "sonner";
import { api, errMsg } from "@/lib/api";
import { Panel } from "@/components/Primitives";
import { Switch } from "@/components/ui/switch";
import { EnginePanel } from "@/components/EnginePanel";
import { TpCapPanel } from "@/components/TpCapPanel";
import { DataSyncPanel } from "@/components/DataSyncPanel";
import { TwinPanel } from "@/components/sync/TwinPanel";
import { OwnBot } from "@/components/settings/OwnBot";
import { Mt5Feed } from "@/components/settings/Mt5Feed";
import { PureMode } from "@/components/presets/PureMode";
import { WatchdogPanel } from "@/components/autotrade/WatchdogPanel";

const ALL_PAIRS = ["EURUSD", "GBPUSD", "USDJPY", "USDCHF", "AUDUSD", "NZDUSD", "USDCAD", "EURGBP", "EURJPY", "EURCHF", "EURAUD", "EURNZD", "EURCAD", "GBPJPY", "GBPCHF", "GBPAUD", "GBPNZD", "GBPCAD", "AUDJPY", "AUDCHF", "AUDNZD", "AUDCAD", "NZDJPY", "NZDCHF", "NZDCAD", "CADJPY", "CADCHF", "CHFJPY", "XAUUSD"];

const Field = ({ label, children, hint }) => (
  <div className="mb-4">
    <div className="text-xs text-neutral-400 mb-1.5">{label}</div>
    {children}
    {hint && <div className="text-[11px] text-neutral-600 mt-1">{hint}</div>}
  </div>
);
const Input = (p) => <input {...p} className="w-full h-9 bg-[#0a0a0a] border border-[#262626] px-3 font-mono text-sm outline-none focus:border-[#3b82f6] transition-colors" />;
const Btn = ({ children, primary, ...p }) => (
  <button {...p} className={`h-9 px-4 text-sm rounded-sm transition-colors duration-150 ${primary ? "bg-[#3b82f6] hover:bg-blue-500 text-white" : "border border-[#262626] hover:border-neutral-500"}`}>{children}</button>
);

export default function Settings() {
  const [s, setS] = useState(null);
  const [form, setForm] = useState({});
  const [chats, setChats] = useState([]);
  const [hook, setHook] = useState(null);
  const [okey, setOkey] = useState("");
  const [report, setReport] = useState("");
  const loadHook = () => api.get("/telegram/webhook-info").then((r) => setHook(r.data)).catch(() => setHook(null));
  const load = () => api.get("/settings").then((r) => { setS(r.data); setForm({ risk_limit_pct: r.data.risk_limit_pct, default_risk_pct: r.data.default_risk_pct, limit_cancel_bars: r.data.limit_cancel_bars, telegram_chat_id: r.data.telegram_chat_id, oanda_account: r.data.oanda_account, oanda_token: "", oanda_env: r.data.oanda_env, tv_exchange: r.data.tv_exchange }); });
  useEffect(() => { load(); loadHook(); }, []);
  const save = async (patch) => {
    try { const r = await api.put("/settings", patch); setS(r.data); toast.success("Сохранено"); window.dispatchEvent(new Event("fvg:refresh")); } catch (e) { toast.error(errMsg(e)); }
  };
  const call = async (fn, ok) => { try { const r = await fn(); ok(r.data); } catch (e) { toast.error(errMsg(e)); } };
  if (!s) return <div className="font-mono text-xs text-neutral-500 animate-pulse">загрузка…</div>;
  const f = (k) => ({ value: form[k] ?? "", onChange: (e) => setForm({ ...form, [k]: e.target.value }) });
  const togglePair = (p) => save({ pairs: s.pairs.includes(p) ? s.pairs.filter((x) => x !== p) : [...s.pairs, p] });

  return (
    <div className="space-y-6">
      <h1 className="font-display font-bold tracking-tight text-3xl sm:text-4xl lg:text-5xl">Настройки</h1>
      <PureMode testId="settings-pure-mode" onChange={load} />
      <EnginePanel signalSource={s.signal_source} onSource={(v) => save({ signal_source: v })} />
      <TpCapPanel />
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <Panel title="Риск" testId="settings-risk-panel">
          <Field label="Лимит суммарного риска на валюту, %" hint="Сделки сверх лимита → «пропущено по риску»"><Input data-testid="risk-limit-input" type="number" step="0.5" {...f("risk_limit_pct")} /></Field>
          <Field label="Риск на сделку по умолчанию, %"><Input data-testid="default-risk-input" type="number" step="0.1" {...f("default_risk_pct")} /></Field>
          <Field label="Отмена лимита через N свечей H4"><Input data-testid="cancel-bars-input" type="number" {...f("limit_cancel_bars")} /></Field>
          <Btn primary data-testid="risk-save-button" onClick={() => save({ risk_limit_pct: Number(form.risk_limit_pct), default_risk_pct: Number(form.default_risk_pct), limit_cancel_bars: Number(form.limit_cancel_bars) })}>Сохранить</Btn>
        </Panel>

        <Panel title="Telegram" testId="settings-telegram-panel">
          <div className="flex items-center justify-between mb-4">
            <span className="text-sm">Отправка в Telegram</span>
            <Switch data-testid="telegram-enabled-switch" checked={s.telegram_enabled} onCheckedChange={(v) => save({ telegram_enabled: v })} />
          </div>
          {s.is_admin
            ? <div className="text-xs mb-3 font-mono">{s.telegram_bot_configured ? <span className="text-emerald-400">● бот платформы подключён</span> : <span className="text-red-400">● нет TELEGRAM_BOT_TOKEN</span>}</div>
            : <OwnBot s={s} onChange={() => { load(); loadHook(); }} />}
          <Field label="Chat ID" hint="Напишите боту /start (или добавьте в канал), затем «Найти чат»"><Input data-testid="telegram-chat-input" {...f("telegram_chat_id")} /></Field>
          <div className="flex flex-wrap gap-2">
            <Btn primary data-testid="telegram-save-button" onClick={() => save({ telegram_chat_id: form.telegram_chat_id })}>Сохранить</Btn>
            <Btn data-testid="telegram-detect-button" onClick={() => call(() => api.get("/telegram/detect-chat"), (d) => { setChats(d.chats); if (!d.chats.length) toast("Чатов не найдено — напишите боту сообщение"); })}>Найти чат</Btn>
            <Btn data-testid="telegram-test-button" onClick={() => call(() => api.post("/telegram/test"), () => toast.success("Тест отправлен"))}>Тест</Btn>
          </div>
          <div className="mt-4 pt-4 border-t border-[#1a1a1a]" data-testid="telegram-buttons-block">
            <div className="text-xs text-neutral-400 mb-1.5">Кнопки «Взял / Пропустил» под сигналом</div>
            <div data-testid="telegram-webhook-status" className="font-mono text-[11px] mb-2 break-all">
              {hook?.url ? <span className={hook.url.startsWith(window.location.origin) ? "text-emerald-400" : "text-amber-400"}>● {hook.url}{hook.url.startsWith(window.location.origin) ? "" : " (другой адрес)"}</span> : <span className="text-amber-400">● не подключены</span>}
              {hook?.last_error && <div className="text-red-400">{hook.last_error}</div>}
            </div>
            <Btn data-testid="telegram-webhook-button" onClick={() => call(() => api.post("/telegram/set-webhook", { base_url: window.location.origin }), () => { toast.success("Кнопки подключены к этому адресу"); loadHook(); })}>Подключить к этому адресу</Btn>
          </div>
          {chats.map((c) => (
            <button key={c.id} data-testid={`telegram-chat-${c.id}`} onClick={() => { setForm({ ...form, telegram_chat_id: String(c.id) }); save({ telegram_chat_id: String(c.id) }); }}
              className="mt-2 w-full text-left font-mono text-xs border border-[#262626] hover:border-[#3b82f6] px-3 py-2">{c.id} · {c.title} · {c.type}</button>
          ))}
        </Panel>

        <Panel title="Свечи" testId="settings-oanda-panel">
          <Field label="Источник свечей" hint={s.candle_source === "mt5" ? "MetaTrader 5 — свечи вашего брокера от советника FVG_MT5_Bridge; чего нет у брокера — из TradingView (голубые свечи)" : "TradingView — публичный фид графиков (неофициальный, без ключа)"}>
            <div className="flex flex-wrap gap-2">{[["tradingview", "TradingView"], ["mt5", "MetaTrader 5"], ["oanda", "OANDA v20"], ["demo", "Demo"]].map(([v, l]) => (
              <button key={v} data-testid={`candle-source-${v}`} onClick={() => save({ candle_source: v })} className={`h-8 px-3 text-xs border transition-colors ${s.candle_source === v ? "border-[#3b82f6] bg-[#3b82f6]/15 text-white" : "border-[#262626] text-neutral-500 hover:text-white"}`}>{l}</button>
            ))}</div>
          </Field>
          {s.candle_source === "tradingview" && (
            <Field label="Биржа/фид TradingView" hint="Префикс тикера: OANDA:EURUSD, FX:EURUSD, FX_IDC:EURUSD…">
              <div className="flex gap-2"><Input data-testid="tv-exchange-input" {...f("tv_exchange")} />
                <Btn data-testid="tv-exchange-save" onClick={() => save({ tv_exchange: form.tv_exchange })}>OK</Btn></div>
            </Field>
          )}
          <div className="border-t border-[#1a1a1a] pt-3 mb-3 text-[11px] uppercase tracking-[0.15em] text-neutral-500">OANDA v20</div>
          <div className="text-xs mb-3 font-mono">{s.oanda_configured ? <span className="text-emerald-400">● токен {s.oanda_token_masked}</span> : <span className="text-neutral-500">● не подключена</span>}</div>
          <Field label="API токен" hint="Хранится на бэкенде, в браузер не возвращается"><Input data-testid="oanda-token-input" type="password" placeholder="новый токен" {...f("oanda_token")} /></Field>
          <Field label="Account ID"><Input data-testid="oanda-account-input" {...f("oanda_account")} /></Field>
          <Field label="Среда">
            <div className="flex gap-2">{["practice", "live"].map((e) => (
              <button key={e} data-testid={`oanda-env-${e}`} onClick={() => setForm({ ...form, oanda_env: e })} className={`h-8 px-3 text-xs border ${form.oanda_env === e ? "border-[#3b82f6] text-white" : "border-[#262626] text-neutral-500"}`}>{e}</button>
            ))}</div>
          </Field>
          <div className="flex gap-2">
            <Btn primary data-testid="oanda-save-button" onClick={() => save({ oanda_account: form.oanda_account, oanda_env: form.oanda_env, ...(form.oanda_token ? { oanda_token: form.oanda_token } : {}) })}>Сохранить</Btn>
            <Btn data-testid="oanda-test-button" onClick={() => call(() => api.get("/candles/test"), (d) => toast.success(`Источник: ${d.source} · close ${d.last?.c}`))}>Проверить</Btn>
          </div>
        </Panel>
      </div>

      <Mt5Feed />
      <WatchdogPanel />

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <Panel title={`Инструменты · ${s.pairs.length}/${ALL_PAIRS.length}`} className="lg:col-span-2" testId="settings-pairs-panel">
          <div className="flex flex-wrap gap-2">
            {[...ALL_PAIRS, ...s.base_pairs.filter((p) => !ALL_PAIRS.includes(p)), ...(s.mt5_extra || [])].map((p) => (
              <button key={p} data-testid={`pair-toggle-${p}`} onClick={() => togglePair(p)}
                className={`font-mono text-xs px-2.5 py-1.5 border transition-colors duration-150 ${s.pairs.includes(p) ? "border-[#3b82f6] bg-[#3b82f6]/10 text-white" : "border-[#262626] text-neutral-600 hover:text-neutral-300"}`}>{p}</button>
            ))}
          </div>
          <p className="text-[11px] text-neutral-600 mt-3">Один алерт H4 на пару. События по выключенным парам отклоняются.</p>
        </Panel>
        <Panel title="Защита вебхука" testId="settings-security-panel">
          <div className="flex items-center justify-between mb-3">
            <span className="text-sm">Allowlist IP TradingView</span>
            <Switch data-testid="ip-allowlist-switch" checked={s.ip_allowlist} onCheckedChange={(v) => save({ ip_allowlist: v })} />
          </div>
          <div className="font-mono text-[11px] text-neutral-500 mb-3">{s.tv_ips.join(" · ")}</div>
          <div className="flex items-center justify-between">
            <span className="text-sm">Аварийная пауза</span>
            <Switch data-testid="pause-switch" checked={s.paused} onCheckedChange={(v) => save({ paused: v })} />
          </div>
        </Panel>
      </div>

      <Panel title="ИИ (ChatGPT)" testId="settings-ai-panel">
        <div className="text-xs mb-3 font-mono" data-testid="ai-status">
          {s.openai_configured ? <span className="text-emerald-400">● ключ подключён ({s.openai_key_masked})</span> : <span className="text-amber-400">● ключ не задан — советы идут от локальной модели</span>}
        </div>
        <Field label="OpenAI API-ключ" hint="Ключ вида sk-… хранится на бэкенде, в браузер не возвращается; используется наблюдателем и тестером стратегий">
          <Input data-testid="ai-key-input" type="password" placeholder="sk-…" value={okey} onChange={(e) => setOkey(e.target.value)} />
        </Field>
        <div className="flex flex-wrap gap-2">
          <Btn primary data-testid="ai-key-save" onClick={() => call(() => api.put("/settings", { openai_key: okey }), () => { toast.success("Ключ сохранён"); setOkey(""); load(); })} disabled={!okey.trim()}>Сохранить</Btn>
          <Btn data-testid="ai-key-test" onClick={() => call(() => api.post("/settings/ai-test"), (d) => toast.success(`ИИ отвечает: ${d.reply}`))}>Проверить</Btn>
        </div>
      </Panel>

      <Panel title="Вечерняя сводка · Пн–Пт 21:00 МСК" testId="settings-report-panel">
        <p className="text-xs text-neutral-500 mb-3">Открытые сделки, риск по валютам и итог дня в R. Отправляется автоматически по расписанию.</p>
        <div className="flex flex-wrap gap-2 mb-3">
          <Btn data-testid="report-preview-button" onClick={() => call(() => api.get("/report/daily/preview"), (d) => setReport(d.text))}>Предпросмотр</Btn>
          <Btn primary data-testid="report-send-button" onClick={() => call(() => api.post("/report/daily/send"), (d) => { setReport(d.text); d.sent ? toast.success("Сводка отправлена") : toast("Не отправлено: нет chat_id или Telegram выключен"); })}>Отправить сейчас</Btn>
        </div>
        {report && <pre data-testid="report-preview" className="bg-[#0a0a0a] border border-[#262626] p-3 text-xs whitespace-pre-wrap text-neutral-300" dangerouslySetInnerHTML={{ __html: report }} />}
      </Panel>

      <TwinPanel />
      <DataSyncPanel />
      <Panel title="Данные" testId="settings-data-panel">
        <div className="flex flex-wrap gap-2">
          <Btn data-testid="demo-history-button" onClick={() => call(() => api.post("/demo/history", null, { params: { n: 400 } }), (d) => toast.success(`Добавлено ${d.inserted} демо-сделок`))}>Сгенерировать демо-историю (400)</Btn>
          <Btn data-testid="purge-demo-button" onClick={() => call(() => api.delete("/trades", { params: { source: "demo" } }), (d) => toast(`Удалено ${d.deleted}`))}>Удалить демо</Btn>
          <Btn data-testid="purge-backtest-button" onClick={() => call(() => api.delete("/trades", { params: { source: "backtest" } }), (d) => toast(`Удалено ${d.deleted}`))}>Удалить бэктест</Btn>
        </div>
      </Panel>
    </div>
  );
}
