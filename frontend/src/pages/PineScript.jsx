import { useEffect, useState } from "react";
import { Copy, Download } from "lucide-react";
import { toast } from "sonner";
import { api, BACKEND_URL } from "@/lib/api";
import { Panel } from "@/components/Primitives";

const copy = (text) => { navigator.clipboard.writeText(text); toast.success("Скопировано"); };

const Code = ({ text, testId, max = "max-h-[520px]" }) => (
  <div className="relative group">
    <button data-testid={`${testId}-copy`} onClick={() => copy(text)} className="absolute right-2 top-2 flex items-center gap-1 text-xs bg-[#1a1a1a] border border-[#262626] px-2 py-1 hover:border-neutral-500 z-10"><Copy className="w-3 h-3" />Копировать</button>
    <pre data-testid={testId} className={`bg-[#0a0a0a] border border-[#262626] p-4 text-xs leading-relaxed overflow-auto scroll-thin ${max} text-neutral-300`}>{text}</pre>
  </div>
);

const sample = (secret) => JSON.stringify({
  secret, symbol: "EURUSD", strategy: "S1", event: "setup", bar_time: 1718006400000, setup_bar: 1718006400000,
  direction: "long", order_type: "market", entry: 1.0852, sl: 1.0821, tp: 1.0914, rr: 2, risk_pct: 1,
  phase: "correction", phase_bias: "up", spread: 0.00012, target_type: "fixed", tight: false,
  checklist: { "Снят W фрактал": true, "H4 FVG сформирован": true },
}, null, 2);

export default function PineScript() {
  const [code, setCode] = useState("");
  const [secret, setSecret] = useState("");
  useEffect(() => {
    api.get("/pine").then((r) => setCode(r.data));
    api.get("/settings").then((r) => setSecret(r.data.webhook_secret));
  }, []);
  const url = `${BACKEND_URL}/api/webhook/tradingview`;
  const download = () => {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([code], { type: "text/plain" }));
    a.download = "fvg_trader.pine";
    a.click();
  };
  return (
    <div className="space-y-6">
      <div>
        <h1 className="font-display font-bold tracking-tight text-3xl sm:text-4xl lg:text-5xl">Pine Script v5</h1>
        <p className="text-neutral-500 text-sm mt-2">Одна стратегия, все модули внутри. Один алерт H4 на пару через alert().</p>
        <div data-testid="pine-legacy-banner" className="mt-4 border border-amber-500/40 bg-amber-500/10 text-amber-200 text-sm px-4 py-3 max-w-3xl">
          Торговля перенесена в бэкенд: сигналы считаются на сервере по свечам TradingView. Pine-скрипт и вебхук нужны только если в Настройках выбран источник «Pine-вебхук».
        </div>
      </div>
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <Panel title="Webhook URL" testId="webhook-url-panel">
          <div className="flex items-center gap-2"><code data-testid="webhook-url" className="flex-1 text-xs break-all text-[#3b82f6]">{url}</code>
            <button data-testid="webhook-url-copy" onClick={() => copy(url)} className="p-2 border border-[#262626] hover:border-neutral-500"><Copy className="w-3.5 h-3.5" /></button></div>
        </Panel>
        <Panel title="Секрет вебхука" testId="webhook-secret-panel">
          <div className="flex items-center gap-2"><code data-testid="webhook-secret" className="flex-1 text-xs break-all text-[#eab308]">{secret}</code>
            <button data-testid="webhook-secret-copy" onClick={() => copy(secret)} className="p-2 border border-[#262626] hover:border-neutral-500"><Copy className="w-3.5 h-3.5" /></button></div>
          <p className="text-[11px] text-neutral-600 mt-2">Вставьте в input «Секрет вебхука» стратегии.</p>
        </Panel>
        <Panel title="Настройка алерта" testId="alert-howto-panel">
          <ol className="text-xs text-neutral-400 space-y-1 list-decimal pl-4">
            <li>Откройте пару OANDA на H4, добавьте стратегию.</li>
            <li>Alert → Condition: <b>FVG Trader</b> → «Any alert() function call».</li>
            <li>Webhook URL — ссылка слева. Сообщение оставьте пустым.</li>
            <li>Повторите для каждой пары (29 алертов; лимит зависит от тарифа TV).</li>
          </ol>
        </Panel>
      </div>
      <Panel title="Формат события (JSON)" testId="json-template-panel">
        <Code testId="json-template" text={sample(secret)} max="max-h-80" />
        <p className="text-[11px] text-neutral-600 mt-2">События: setup · fill · breakeven · tp · sl · cancel · gap_skip. Для не-setup событий достаточно symbol, strategy, event, bar_time, setup_bar, price.</p>
      </Panel>
      <Panel title="fvg_trader.pine" testId="pine-code-panel"
        right={<button data-testid="pine-download-button" onClick={download} className="flex items-center gap-1 text-xs border border-[#262626] px-2 py-1 hover:border-neutral-500"><Download className="w-3 h-3" />Скачать</button>}>
        <Code testId="pine-code" text={code || "загрузка…"} />
      </Panel>
    </div>
  );
}
