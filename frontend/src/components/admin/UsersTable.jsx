import { useState } from "react";
import { toast } from "sonner";
import { api, errMsg, fmtDate } from "@/lib/api";
import { subLabel } from "@/components/auth/UserMenu";

const money = (v, c = "") => (v == null ? "—" : `${Number(v).toLocaleString("ru-RU", { maximumFractionDigits: 2 })} ${c}`);

const Balance = ({ u }) => {
  const ex = u.autotrade?.executor;
  const st = ex === "bybit" ? u.bybit : u.mt5;
  if (!st?.at && st?.balance == null) return <span className="text-neutral-600">нет связи</span>;
  return (
    <div className="leading-tight">
      <div className="text-white">{money(st.balance, ex === "bybit" ? "USDT" : st.currency || "")}</div>
      <div className="text-[10px] text-neutral-500">средства {money(st.equity)} · {fmtDate(st.at)}</div>
    </div>
  );
};

const Actions = ({ u, reload }) => {
  const [days, setDays] = useState(30);
  const act = async (fn, msg) => { try { await fn(); toast.success(msg); reload(); } catch (e) { toast.error(errMsg(e)); } };
  if (u.role === "admin") return <span className="text-neutral-600">—</span>;
  const pw = () => { const p = window.prompt(`Новый пароль для ${u.email} (мин. 6 символов)`); if (p) act(() => api.post(`/admin/users/${u.user_id}/password`, { password: p }), "Пароль изменён"); };
  return (
    <div className="flex items-center gap-1.5">
      <input data-testid={`admin-days-${u.user_id}`} type="number" min={1} value={days} onChange={(e) => setDays(e.target.value)} className="w-14 h-7 bg-[#0a0a0a] border border-[#262626] px-1.5 text-xs" />
      <button data-testid={`admin-extend-${u.user_id}`} onClick={() => act(() => api.post(`/admin/users/${u.user_id}/extend`, { days: Number(days) }), "Доступ продлён")} className="h-7 px-2 text-xs border border-[#262626] hover:border-emerald-500">+ дни</button>
      <button data-testid={`admin-extend-advisor-${u.user_id}`} title={u.advisor_until ? `ИИ-советник до ${u.advisor_until.slice(0, 10)}` : "ИИ-советник не подключён"} onClick={() => act(() => api.post(`/admin/users/${u.user_id}/extend`, { days: Number(days), product: "advisor" }), "ИИ-советник подключён")} className="h-7 px-2 text-xs border border-[#262626] hover:border-[#eab308]">+ ИИ</button>
      <button data-testid={`admin-block-${u.user_id}`} onClick={() => act(() => api.post(`/admin/users/${u.user_id}/block`, { on: !u.blocked }), u.blocked ? "Разблокирован" : "Заблокирован")} className={`h-7 px-2 text-xs border ${u.blocked ? "border-red-500 text-red-300" : "border-[#262626] hover:border-red-500"}`}>{u.blocked ? "разблок." : "блок"}</button>
      <button data-testid={`admin-pw-${u.user_id}`} onClick={pw} className="h-7 px-2 text-xs border border-[#262626] hover:border-neutral-500">пароль</button>
    </div>
  );
};

export const UsersTable = ({ users, reload }) => (
  <div className="overflow-x-auto scroll-thin" data-testid="admin-users-table">
    <table className="w-full text-xs font-mono">
      <thead><tr className="text-neutral-500 text-left border-b border-[#262626]">
        {["Пользователь", "Доступ", "Исполнитель", "Баланс", "Ордера / сделки", "Telegram", "Вход", ""].map((h) => <th key={h} className="py-2 pr-4 font-normal">{h}</th>)}
      </tr></thead>
      <tbody>{users.map((u) => {
        const l = subLabel(u);
        return (
          <tr key={u.user_id} className="border-b border-[#1a1a1a] align-top" data-testid={`admin-user-${u.user_id}`}>
            <td className="py-2 pr-4"><div className="text-white">{u.email}</div><div className="text-[10px] text-neutral-500">{u.name} · с {fmtDate(u.created_at)}</div></td>
            <td className="py-2 pr-4"><span className={`border px-1.5 py-0.5 text-[10px] uppercase ${l.tone}`}>{l.text}</span>{u.auto_renew && <div className="text-[10px] text-emerald-400 mt-1">автопродление</div>}</td>
            <td className="py-2 pr-4">{u.autotrade?.enabled ? <span className="text-emerald-300">{u.autotrade.executor === "bybit" ? "Bybit" : "MT5"}{u.autotrade.full_auto ? " · авто" : " · полуавто"}</span> : <span className="text-neutral-600">выкл</span>}{u.autotrade?.halted && <div className="text-red-400 text-[10px]">стоп всё</div>}</td>
            <td className="py-2 pr-4"><Balance u={u} /></td>
            <td className="py-2 pr-4">{u.open_orders} / {u.open_trades}</td>
            <td className="py-2 pr-4">{u.telegram ? <span className="text-emerald-400">●</span> : <span className="text-neutral-600">○</span>}</td>
            <td className="py-2 pr-4 text-neutral-500">{fmtDate(u.last_login)}</td>
            <td className="py-2"><Actions u={u} reload={reload} /></td>
          </tr>
        );
      })}</tbody>
    </table>
  </div>
);
