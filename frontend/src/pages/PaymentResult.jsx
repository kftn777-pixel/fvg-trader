import { useEffect, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { api } from "@/lib/api";
import { useAuth } from "@/context/AuthContext";

export default function PaymentResult() {
  const { result } = useParams();
  const [q] = useSearchParams();
  const { check } = useAuth();
  const [st, setSt] = useState(result === "success" ? "checking" : "cancel");
  useEffect(() => {
    const sid = q.get("session_id");
    if (result !== "success" || !sid) return undefined;
    let n = 0;
    const t = setInterval(async () => {
      n += 1;
      try {
        const r = await api.get(`/billing/status/${sid}`);
        if (r.data.payment_status === "paid") { setSt("paid"); clearInterval(t); check(); }
        else if (r.data.status === "expired" || n > 30) { setSt("failed"); clearInterval(t); }
      } catch { if (n > 30) { setSt("failed"); clearInterval(t); } }
    }, 2000);
    return () => clearInterval(t);
  }, [result, q, check]);
  const text = { checking: "Проверяем оплату…", paid: "Оплата прошла — доступ продлён.", failed: "Оплата не подтверждена. Если деньги списались, напишите администратору.", cancel: "Оплата отменена." }[st];
  return (
    <div className="max-w-xl space-y-6 py-12" data-testid="payment-result">
      <h1 className="font-display font-black text-4xl tracking-tight" data-testid="payment-result-text">{text}</h1>
      <Link to="/billing" data-testid="payment-result-back" className="inline-block px-4 py-2 border border-[#262626] hover:border-neutral-500 text-sm transition-colors duration-200">К подписке</Link>
    </div>
  );
}
