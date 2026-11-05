import { useCallback, useState } from "react";
import { toast } from "sonner";
import { CreditCard, Star, Coins, Sparkles } from "lucide-react";
import { api, errMsg, fmtDate } from "@/lib/api";
import { Panel } from "@/components/Primitives";
import { UsdtInvoice } from "@/components/billing/UsdtInvoice";

const Btn = ({ id, icon: Icon, label, onClick, disabled, busy }) => (
  <button data-testid={`advisor-pay-${id}`} onClick={onClick} disabled={disabled || busy}
    className="h-10 px-4 border border-[#262626] bg-[#0a0a0a] hover:border-[#eab308] disabled:opacity-40 flex items-center gap-2 text-sm transition-colors duration-200">
    <Icon className="w-4 h-4 text-[#eab308]" />{busy ? "…" : label}
  </button>
);

export const AdvisorAddon = ({ p }) => {
  const [busy, setBusy] = useState(null);
  const [usdt, setUsdt] = useState(false);
  const close = useCallback(() => setUsdt(false), []);
  const a = p.advisor;
  const on = a.until && a.until > new Date().toISOString();
  const run = async (id, fn) => { setBusy(id); try { await fn(); } catch (e) { toast.error(errMsg(e)); } finally { setBusy(null); } };
  const stripe = () => run("stripe", async () => { window.location.href = (await api.post("/billing/advisor/stripe/checkout", { origin_url: window.location.origin })).data.checkout_url; });
  const stars = () => run("stars", async () => { window.open((await api.post("/billing/advisor/stars/link")).data.link, "_blank", "noopener"); toast("Счёт открыт в Telegram — после оплаты ИИ-советник подключится автоматически"); });
  return (
    <div id="advisor">
      <Panel title="ИИ-советник по сделкам MT5" testId="billing-advisor">
        <div className="flex items-start gap-3 mb-4">
          <Sparkles className="w-5 h-5 text-[#eab308] mt-0.5" />
          <p className="text-sm text-neutral-400 flex-1">Ежечасные ИИ-сводки по открытым позициям: рекомендация и вероятные сценарии на 4 часа с учётом рынка, истории пары и новостей. Отдельно от основной подписки: <b className="text-white font-mono" data-testid="advisor-price">${a.price_usd}</b> или <b className="text-white font-mono">{a.stars} ⭐</b> за {p.period_days} дней, без автопродления. Бесплатный советник доступен всем.</p>
          {p.user.role !== "admin" && <span data-testid="advisor-status" className={`font-mono text-xs border px-2 py-1 ${on ? "text-emerald-300 border-emerald-500/40" : "text-neutral-400 border-[#262626]"}`}>{on ? `подключён до ${fmtDate(a.until)}` : "не подключён"}</span>}
        </div>
        {p.user.role === "admin" ? <p className="text-xs text-neutral-500">Администратор — ИИ-советник без оплаты, расход идёт с баланса ключа.</p> : (
          <div className="flex flex-wrap gap-2">
            <Btn id="stripe" icon={CreditCard} label={`Карта · $${a.price_usd}`} onClick={stripe} disabled={!p.methods.stripe} busy={busy === "stripe"} />
            <Btn id="stars" icon={Star} label={`Stars · ${a.stars} ⭐`} onClick={stars} disabled={!p.methods.stars} busy={busy === "stars"} />
            <Btn id="usdt" icon={Coins} label={`USDT · ≈${a.price_usd}`} onClick={() => setUsdt(true)} disabled={!p.methods.usdt} />
          </div>
        )}
        {usdt && <div className="mt-4"><UsdtInvoice onClose={close} product="advisor" /></div>}
      </Panel>
    </div>
  );
};
