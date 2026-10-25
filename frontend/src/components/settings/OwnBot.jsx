import { useState } from "react";
import { toast } from "sonner";
import { api, errMsg } from "@/lib/api";

export const OwnBot = ({ s, onChange }) => {
  const [token, setToken] = useState("");
  const [busy, setBusy] = useState(false);
  const run = async (fn, msg) => { setBusy(true); try { const r = await fn(); toast.success(msg(r.data)); setToken(""); onChange(); } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); } };
  if (s.telegram_own_bot) return (
    <div className="mb-4 text-xs font-mono flex items-center gap-3" data-testid="own-bot-connected">
      <span className="text-emerald-400">● ваш бот @{s.telegram_bot_username}</span>
      <button data-testid="own-bot-disconnect" disabled={busy} onClick={() => run(() => api.delete("/telegram/bot"), () => "Бот отключён")} className="text-neutral-500 hover:text-red-400 underline">отключить</button>
    </div>
  );
  return (
    <div className="mb-4 space-y-2" data-testid="own-bot-form">
      <div className="text-xs text-neutral-400">Ваш Telegram-бот</div>
      <p className="text-[11px] text-neutral-600 leading-relaxed">Откройте @BotFather → /newbot → скопируйте токен сюда. Сигналы, кнопки и ИИ-помощник будут работать через вашего бота.</p>
      <div className="flex gap-2">
        <input data-testid="own-bot-token-input" value={token} onChange={(e) => setToken(e.target.value)} placeholder="123456:ABC…" type="password"
          className="flex-1 h-9 bg-[#0a0a0a] border border-[#262626] px-3 font-mono text-sm outline-none focus:border-[#3b82f6]" />
        <button data-testid="own-bot-connect" disabled={busy || token.length < 20} onClick={() => run(() => api.post("/telegram/bot", { token, base_url: window.location.origin }), (d) => `Бот @${d.username} подключён — напишите ему /start и нажмите «Найти чат»`)}
          className="h-9 px-4 text-sm bg-[#3b82f6] hover:bg-blue-500 disabled:opacity-40 text-white">Подключить</button>
      </div>
    </div>
  );
};
