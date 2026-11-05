import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import { CreditCard, Star, Coins, ShieldCheck } from "lucide-react";
import { api, errMsg, fmtDate } from "@/lib/api";
import { Panel } from "@/components/Primitives";
import { useAuth } from "@/context/AuthContext";
import { subLabel } from "@/components/auth/UserMenu";
import { UsdtInvoice } from "@/components/billing/UsdtInvoice";
import { ReferralPanel } from "@/components/billing/ReferralPanel";
import { LeaderboardPanel } from "@/components/billing/LeaderboardPanel";
import { AdvisorAddon } from "@/components/billing/AdvisorAddon";

const METHOD_RU = { stripe: "Карта / Stripe", stars: "Telegram Stars", usdt: "USDT TRC20", manual: "Вручную (админ)", referral: "Бонус за друга", referral_top: "Приз рейтинга", trial: "Пробный период" };

const Method = ({ id, icon: Icon, title, desc, price, onClick, disabled, busy }) => (
  <button data-testid={`pay-${id}`} onClick={onClick} disabled={disabled || busy}
    className="group text-left p-5 border border-[#262626] bg-[#0d0d0d] hover:border-[#3b82f6] disabled:opacity-40 disabled:hover:border-[#262626] transition-colors duration-200 flex flex-col gap-3">
    <div className="flex items-center gap-3"><Icon className="w-5 h-5 text-[#eab308]" /><span className="font-medium">{title}</span><span className="ml-auto font-mono text-sm text-white">{price}</span></div>
    <p className="text-xs text-neutral-500 leading-relaxed">{desc}</p>
    <span className="mt-auto text-xs font-mono text-[#3b82f6] group-hover:text-white transition-colors duration-200">{disabled ? "не настроено" : busy ? "…" : "Оплатить →"}</span>
  </button>
);

const Status = ({ u, onCancel }) => {
  const l = subLabel(u);
  return (
    <Panel title="Ваш доступ" testId="billing-status">
      <div className="flex flex-wrap items-center gap-6">
        <span className={`font-mono text-xs uppercase tracking-wider border px-2 py-1 ${l.tone}`} data-testid="billing-status-badge">{l.text}</span>
        {u.trial_until && u.trial_until > new Date().toISOString() && <span className="text-sm text-neutral-400">Пробный период до <b className="text-white font-mono">{fmtDate(u.trial_until)}</b></span>}
        {u.paid_until && <span className="text-sm text-neutral-400">Оплачено до <b className="text-white font-mono" data-testid="billing-paid-until">{fmtDate(u.paid_until)}</b></span>}
        {u.auto_renew && <span className="text-sm text-emerald-300 flex items-center gap-1"><ShieldCheck className="w-4 h-4" />автопродление · {METHOD_RU[u.sub_method]}</span>}
        {u.auto_renew && u.sub_method === "stripe" && <button data-testid="billing-cancel-stripe" onClick={onCancel} className="text-xs text-neutral-500 hover:text-red-400 underline">отключить автопродление</button>}
      </div>
    </Panel>
  );
};

export default function Billing() {
  const { check } = useAuth();
  const [p, setP] = useState(null);
  const [busy, setBusy] = useState(null);
  const [usdt, setUsdt] = useState(false);
  const load = useCallback(() => api.get("/billing/plan").then((r) => setP(r.data)), []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { if (p && window.location.hash === "#advisor") document.getElementById("advisor")?.scrollIntoView({ behavior: "smooth" }); }, [p]);
  const closeUsdt = useCallback(() => setUsdt(false), []);
  if (!p) return <div className="font-mono text-xs text-neutral-500 animate-pulse">загрузка…</div>;
  const run = async (id, fn) => { setBusy(id); try { await fn(); } catch (e) { toast.error(errMsg(e)); } finally { setBusy(null); } };
  const stripePay = () => run("stripe", async () => { window.location.href = (await api.post("/billing/stripe/checkout", { origin_url: window.location.origin })).data.checkout_url; });
  const starsPay = () => run("stars", async () => { window.open((await api.post("/billing/stars/link")).data.link, "_blank", "noopener"); toast("Счёт открыт в Telegram — после оплаты доступ продлится автоматически"); });
  const cancel = () => run("cancel", async () => { await api.post("/billing/stripe/cancel"); toast.success("Автопродление отключено"); await check(); load(); });
  const u = p.user;
  return (
    <div className="space-y-6 max-w-5xl" data-testid="billing-page">
      <div>
        <h1 className="font-display font-black text-4xl sm:text-5xl tracking-tight">Подписка</h1>
        <p className="text-sm text-neutral-400 mt-2">{p.trial_days} дней бесплатно, затем <b className="text-white font-mono" data-testid="billing-price">${p.price_usd}</b> за {p.period_days} дней. Без подписки движок, сигналы и автоторговля останавливаются, данные сохраняются.</p>
      </div>
      {u.role === "admin" ? <Panel title="Ваш доступ"><p className="text-sm text-neutral-400">Администратор — доступ без ограничений.</p></Panel> : <Status u={u} onCancel={cancel} />}
      <div className="grid sm:grid-cols-3 gap-4">
        <Method id="stripe" icon={CreditCard} title="Карта и кошельки" price={`$${p.price_usd}`} disabled={!p.methods.stripe} busy={busy === "stripe"} onClick={stripePay}
          desc="Visa, Mastercard, Apple Pay, Google Pay, Link и местные способы оплаты вашей страны (через Stripe). Автопродление каждый месяц, отключается в один клик." />
        <Method id="stars" icon={Star} title="Telegram Stars" price={`${p.stars} ⭐`} disabled={!p.methods.stars} busy={busy === "stars"} onClick={starsPay}
          desc="Оплата звёздами прямо в Telegram — удобно, если карта не проходит. Автопродление каждые 30 дней; отменить можно в настройках Telegram." />
        <Method id="usdt" icon={Coins} title="USDT (TRC20)" price={`≈${p.price_usd} USDT`} disabled={!p.methods.usdt} onClick={() => setUsdt(true)}
          desc="Перевод с любой биржи или кошелька в сети TRON. Оплата находится в блокчейне автоматически за 1–3 минуты. Продление — вручную раз в месяц." />
      </div>
      {usdt && <UsdtInvoice onClose={closeUsdt} />}
      <AdvisorAddon p={p} />
      <ReferralPanel />
      <LeaderboardPanel />
      <Panel title="История платежей" testId="billing-history">
        {!p.payments.length ? <p className="text-sm text-neutral-500">Платежей пока нет.</p> : (
          <table className="w-full text-sm font-mono">
            <tbody>{p.payments.map((x) => (
              <tr key={x.id} className="border-b border-[#1a1a1a]" data-testid={`billing-payment-${x.id}`}>
                <td className="py-2 text-neutral-500">{fmtDate(x.created_at)}</td><td>{METHOD_RU[x.method] || x.method}{x.product === "advisor" ? " · ИИ-советник" : ""}</td>
                <td>{x.amount} {x.currency}</td><td className={x.status === "paid" ? "text-emerald-400" : "text-amber-300"}>{x.status === "paid" ? `оплачено · до ${fmtDate(x.until)}` : "ожидает"}</td>
              </tr>
            ))}</tbody>
          </table>
        )}
      </Panel>
    </div>
  );
}
