import { useEffect, useState } from "react";
import { Copy, Check, Gift } from "lucide-react";
import { api, fmtDate } from "@/lib/api";
import { Panel } from "@/components/Primitives";

export const ReferralPanel = () => {
  const [r, setR] = useState(null);
  const [ok, setOk] = useState(false);
  useEffect(() => { api.get("/billing/referrals").then((x) => setR(x.data)).catch(() => {}); }, []);
  if (!r) return null;
  const link = `${window.location.origin}/showcase?ref=${r.code}`;
  const copy = () => { navigator.clipboard.writeText(link); setOk(true); setTimeout(() => setOk(false), 1500); };
  return (
    <Panel title="Пригласить друга" testId="referral-panel">
      <div className="flex items-start gap-3 mb-4">
        <Gift className="w-5 h-5 text-[#eab308] shrink-0 mt-0.5" />
        <p className="text-sm text-neutral-300">Друг получает <b className="text-white">+{r.days} дней</b> к пробному периоду, а вы — <b className="text-white">+{r.days} дней доступа</b> за каждого друга, который оплатит подписку.</p>
      </div>
      <div className="flex gap-2">
        <code data-testid="referral-link" className="flex-1 min-w-0 truncate bg-[#0a0a0a] border border-[#262626] px-3 py-2 text-sm">{link}</code>
        <button data-testid="referral-copy" onClick={copy} className="px-3 border border-[#262626] hover:border-neutral-500 inline-flex items-center gap-2 text-sm transition-colors duration-200">
          {ok ? <Check className="w-4 h-4 text-emerald-400" /> : <Copy className="w-4 h-4" />}{ok ? "Скопировано" : "Копировать"}
        </button>
      </div>
      <div className="grid grid-cols-3 gap-3 mt-4 font-mono">
        {[["Пришли", r.invited, "referral-invited"], ["Оплатили", r.paid, "referral-paid"], ["Заработано дней", r.days_earned, "referral-days"]].map(([k, v, id]) => (
          <div key={k} className="border border-[#262626] p-3"><div className="text-[10px] uppercase tracking-wider text-neutral-500">{k}</div><div data-testid={id} className="text-xl mt-1">{v}</div></div>
        ))}
      </div>
      {r.friends.length > 0 && (
        <div className="mt-4 space-y-1 text-xs font-mono">
          {r.friends.map((f, i) => (
            <div key={i} className="flex flex-wrap gap-x-4 justify-between border-b border-[#1a1a1a] py-1" data-testid={`referral-friend-${i}`}>
              <span>{f.email}</span><span className="text-neutral-500">{fmtDate(f.created_at)}</span>
              <span className={f.paid ? "text-emerald-400" : "text-neutral-500"}>{f.paid ? `+${r.days} дн.` : "пробный"}</span>
            </div>
          ))}
        </div>
      )}
    </Panel>
  );
};
