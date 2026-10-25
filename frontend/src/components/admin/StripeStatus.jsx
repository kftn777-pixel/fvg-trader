import { useEffect, useState } from "react";
import { ExternalLink } from "lucide-react";
import { api } from "@/lib/api";

export const StripeStatus = () => {
  const [s, setS] = useState(null);
  useEffect(() => { api.get("/admin/stripe").then((r) => setS(r.data)).catch(() => {}); }, []);
  if (!s) return null;
  const live = s.mode === "live";
  return (
    <div className="mb-6 p-4 border border-[#262626] bg-[#0d0d0d] flex flex-wrap items-center gap-4" data-testid="admin-stripe-status">
      <span className={`font-mono text-xs uppercase border px-2 py-1 ${live ? "text-emerald-300 border-emerald-500/40" : "text-amber-300 border-amber-500/40"}`} data-testid="admin-stripe-mode">
        Stripe · {live ? "боевой режим" : "тестовый режим"}
      </span>
      {live ? <span className="text-sm text-neutral-400">Карты списываются по-настоящему, выплаты — на ваш счёт Stripe.</span> : (
        <>
          <span className="text-sm text-neutral-400 flex-1 min-w-[260px]">Чтобы принимать реальные платежи, подтвердите аккаунт Stripe (данные и счёт для выплат). После подтверждения боевые ключи подключатся автоматически при публикации.</span>
          {s.onboarding_url && <a href={s.onboarding_url} target="_blank" rel="noopener noreferrer" data-testid="admin-stripe-claim"
            className="h-9 px-4 bg-[#635bff] hover:bg-[#7a73ff] text-white text-sm inline-flex items-center gap-2 transition-colors duration-200">Подтвердить аккаунт Stripe<ExternalLink className="w-4 h-4" /></a>}
        </>
      )}
    </div>
  );
};
