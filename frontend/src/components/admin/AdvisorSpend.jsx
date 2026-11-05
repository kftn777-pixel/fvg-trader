import { useEffect, useState } from "react";
import { api, fmtDate } from "@/lib/api";

export const AdvisorSpend = () => {
  const [rows, setRows] = useState(null);
  useEffect(() => { api.get("/admin/advisor-spend").then((r) => setRows(r.data)); }, []);
  if (!rows) return <span className="font-mono text-xs text-neutral-500">загрузка…</span>;
  const tot = rows.reduce((a, r) => a + r.d30, 0);
  return (
    <div className="space-y-3" data-testid="admin-advisor-spend">
      <p className="text-xs text-neutral-400">Расход ключа на ИИ-советника (оценка по токенам) · за 30 дней всего <b className="text-white font-mono" data-testid="admin-advisor-total">${tot.toFixed(3)}</b></p>
      <table className="w-full text-xs font-mono">
        <thead><tr className="text-left text-neutral-500"><th className="py-1 font-normal">Пользователь</th><th className="font-normal">Советники</th><th className="font-normal">Модель</th><th className="font-normal">ИИ оплачен до</th><th className="font-normal text-right">Сегодня</th><th className="font-normal text-right">30 дней</th><th className="font-normal text-right">Сводок</th></tr></thead>
        <tbody>{rows.map((r) => (
          <tr key={r.user_id} className="border-t border-[#1a1a1a]" data-testid={`admin-advisor-${r.user_id}`}>
            <td className="py-1.5">{r.email}</td>
            <td>{[r.free_on && "бесплатный", r.paid_on && "ИИ"].filter(Boolean).join(" + ") || "—"}</td>
            <td className="text-neutral-400">{r.model}</td>
            <td className="text-neutral-400">{r.role === "admin" ? "админ" : r.advisor_until ? fmtDate(r.advisor_until) : "—"}</td>
            <td className="text-right">${r.today.toFixed(3)}</td><td className="text-right text-white">${r.d30.toFixed(3)}</td><td className="text-right">{r.runs_30d}</td>
          </tr>
        ))}</tbody>
      </table>
    </div>
  );
};
