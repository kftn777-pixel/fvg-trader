import { useEffect, useState } from "react";
import { toast } from "sonner";
import { api, errMsg, fmtDate, fmtPrice } from "@/lib/api";

const ST = { queued: "в очереди", confirm: "ждёт подтверждения", sent: "отправлено", placed: "лимитка", filled: "в позиции", closed: "закрыто",
  cancelled: "снято", rejected: "отклонено", skipped: "пропущено", expired: "отменено" };
const TONE = { filled: "text-emerald-300", placed: "text-sky-300", sent: "text-sky-300", queued: "text-amber-300", confirm: "text-amber-300", rejected: "text-red-400", skipped: "text-neutral-500" };

export const OrdersTable = ({ users }) => {
  const [rows, setRows] = useState(null);
  const [f, setF] = useState({ status: "active", user_id: "" });
  useEffect(() => {
    setRows(null);
    api.get("/admin/orders", { params: { status: f.status || undefined, user_id: f.user_id || undefined } }).then((r) => setRows(r.data)).catch((e) => toast.error(errMsg(e)));
  }, [f]);
  const sel = "h-8 bg-[#0a0a0a] border border-[#262626] px-2 text-xs";
  return (
    <div className="space-y-3">
      <div className="flex gap-2">
        <select data-testid="admin-orders-status" className={sel} value={f.status} onChange={(e) => setF({ ...f, status: e.target.value })}>
          <option value="active">Активные</option><option value="">Все</option>{Object.entries(ST).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        <select data-testid="admin-orders-user" className={sel} value={f.user_id} onChange={(e) => setF({ ...f, user_id: e.target.value })}>
          <option value="">Все пользователи</option>{users.map((u) => <option key={u.user_id} value={u.user_id}>{u.email}</option>)}
        </select>
        <span className="ml-auto text-xs text-neutral-500 font-mono self-center" data-testid="admin-orders-count">{rows ? `${rows.length} ордеров` : "…"}</span>
      </div>
      <div className="overflow-x-auto scroll-thin" data-testid="admin-orders-table">
        <table className="w-full text-xs font-mono">
          <thead><tr className="text-neutral-500 text-left border-b border-[#262626]">{["Время", "Пользователь", "Инструмент", "Сторона", "Вход / SL / TP", "Статус", "Примечание"].map((h) => <th key={h} className="py-2 pr-4 font-normal">{h}</th>)}</tr></thead>
          <tbody>{(rows || []).map((o) => (
            <tr key={`${o.user_id}-${o.oid}`} className="border-b border-[#1a1a1a]" data-testid={`admin-order-${o.oid}`}>
              <td className="py-1.5 pr-4 text-neutral-500">{fmtDate(o.created_at)}</td>
              <td className="pr-4">{o.email}</td>
              <td className="pr-4 text-white">{o.symbol}{o.bybit_symbol && o.bybit_symbol !== o.symbol ? ` → ${o.bybit_symbol}` : ""}</td>
              <td className={`pr-4 ${o.direction === "long" ? "text-emerald-400" : "text-red-400"}`}>{o.direction === "long" ? "Long" : o.direction === "short" ? "Short" : o.type}</td>
              <td className="pr-4">{fmtPrice(o.entry, o.symbol)} / {fmtPrice(o.sl, o.symbol)} / {fmtPrice(o.tp, o.symbol)}</td>
              <td className={`pr-4 ${TONE[o.status] || ""}`}>{ST[o.status] || o.status}</td>
              <td className="text-neutral-500 max-w-[280px] truncate" title={o.note || o.reason}>{o.note || o.reason || ""}</td>
            </tr>
          ))}</tbody>
        </table>
        {rows && !rows.length && <p className="text-sm text-neutral-500 py-4">Ордеров нет.</p>}
      </div>
    </div>
  );
};

const METHOD_RU = { stripe: "Stripe", stars: "Telegram Stars", usdt: "USDT TRC20", manual: "Вручную", referral: "Бонус за друга", referral_top: "Приз рейтинга", trial: "Пробный период" };

export const PaymentsTable = () => {
  const [rows, setRows] = useState([]);
  useEffect(() => { api.get("/admin/payments").then((r) => setRows(r.data)); }, []);
  return (
    <table className="w-full text-xs font-mono" data-testid="admin-payments-table">
      <thead><tr className="text-neutral-500 text-left border-b border-[#262626]">{["Время", "Пользователь", "Способ", "Сумма", "Статус", "До"].map((h) => <th key={h} className="py-2 pr-4 font-normal">{h}</th>)}</tr></thead>
      <tbody>{rows.map((p) => (
        <tr key={p.id} className="border-b border-[#1a1a1a]">
          <td className="py-1.5 pr-4 text-neutral-500">{fmtDate(p.created_at)}</td><td className="pr-4">{p.email}</td><td className="pr-4">{METHOD_RU[p.method] || p.method}</td>
          <td className="pr-4">{p.amount ?? "—"} {p.currency || ""}</td>
          <td className={`pr-4 ${p.status === "paid" ? "text-emerald-400" : "text-amber-300"}`}>{p.status}</td><td>{fmtDate(p.until)}</td>
        </tr>
      ))}</tbody>
    </table>
  );
};
