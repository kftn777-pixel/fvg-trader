import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { Copy, Check, Loader2 } from "lucide-react";
import { api, errMsg, fmtDate } from "@/lib/api";
import { useAuth } from "@/context/AuthContext";

const CopyRow = ({ label, value, testId }) => {
  const [ok, setOk] = useState(false);
  const copy = () => { navigator.clipboard.writeText(String(value)); setOk(true); setTimeout(() => setOk(false), 1500); };
  return (
    <div className="flex items-center gap-2">
      <span className="text-xs text-neutral-500 w-20 shrink-0">{label}</span>
      <code data-testid={testId} className="flex-1 min-w-0 truncate bg-[#0a0a0a] border border-[#262626] px-2 py-1.5 text-sm text-white">{value}</code>
      <button data-testid={`${testId}-copy`} onClick={copy} title="Скопировать" className="p-2 border border-[#262626] hover:border-neutral-500 transition-colors duration-200">
        {ok ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Copy className="w-3.5 h-3.5" />}
      </button>
    </div>
  );
};

export const UsdtInvoice = ({ onClose, product = "sub" }) => {
  const { check } = useAuth();
  const [inv, setInv] = useState(null);
  const started = useRef(false);
  useEffect(() => {
    if (started.current) return;
    started.current = true;
    api.post("/billing/usdt/invoice", null, { params: { product } }).then((r) => setInv(r.data)).catch((e) => { toast.error(errMsg(e)); onClose(); });
  }, [onClose, product]);
  useEffect(() => {
    if (!inv || inv.status !== "pending") return undefined;
    const t = setInterval(() => api.get(`/billing/usdt/${inv.id}`).then((r) => {
      setInv(r.data);
      if (r.data.status === "paid") { toast.success(product === "advisor" ? "Оплата получена — ИИ-советник подключён" : "Оплата получена — доступ продлён"); check(); }
    }).catch(() => {}), 15000);
    return () => clearInterval(t);
  }, [inv, check, product]);
  if (!inv) return <div className="font-mono text-xs text-neutral-500 animate-pulse p-4">создаём счёт…</div>;
  if (inv.status === "paid") return <div data-testid="usdt-paid" className="p-4 border border-emerald-500/40 bg-emerald-500/10 text-emerald-200 text-sm">Оплата найдена в блокчейне. {product === "advisor" ? "ИИ-советник подключён" : "Доступ продлён"} до {fmtDate(inv.until)}.</div>;
  return (
    <div data-testid="usdt-invoice" className="space-y-3 p-4 border border-[#262626] bg-[#0d0d0d]">
      <p className="text-sm text-neutral-300">Отправьте <b className="text-white">ровно эту сумму</b> USDT в сети <b className="text-white">TRON (TRC20)</b>. Копейки в сумме — ваш личный код платежа: по ним мы находим перевод.</p>
      <CopyRow label="Сумма" value={inv.amount} testId="usdt-amount" />
      <CopyRow label="Адрес" value={inv.address} testId="usdt-address" />
      <div className="flex items-center gap-2 text-xs text-neutral-500 font-mono" data-testid="usdt-status">
        <Loader2 className="w-3.5 h-3.5 animate-spin" />ждём перевод · проверка каждые 15 с · счёт до {fmtDate(inv.expires_at)}
      </div>
      <p className="text-[11px] text-neutral-600">Перевод из другой сети (ERC20, BEP20) или на другую сумму автоматически не засчитается. Комиссию сети оплачивает отправитель.</p>
    </div>
  );
};
