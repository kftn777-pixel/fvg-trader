import { useEffect, useState } from "react";
import { Trophy, Crown } from "lucide-react";
import { api } from "@/lib/api";
import { Panel } from "@/components/Primitives";

const MONTHS = ["январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь", "октябрь", "ноябрь", "декабрь"];
const monthRu = (m) => `${MONTHS[Number(m.slice(5, 7)) - 1]} ${m.slice(0, 4)}`;
const PLACE = ["text-[#eab308]", "text-neutral-300", "text-[#f97316]"];

const Row = ({ r }) => (
  <tr data-testid={`leaderboard-row-${r.place}`} className={`border-b border-[#1a1a1a] ${r.me ? "bg-[#3b82f6]/10" : ""}`}>
    <td className={`py-2 pl-2 w-12 font-bold ${PLACE[r.place - 1] || "text-neutral-500"}`}>{r.place === 1 ? <Crown className="w-4 h-4" /> : r.place}</td>
    <td className={r.me ? "text-white" : ""}>{r.name}</td>
    <td className="text-right pr-2 text-emerald-400">{r.paid}</td>
  </tr>
);

export const LeaderboardPanel = () => {
  const [d, setD] = useState(null);
  useEffect(() => { api.get("/billing/leaderboard").then((r) => setD(r.data)).catch(() => {}); }, []);
  if (!d) return null;
  return (
    <Panel title={`Рейтинг пригласивших · ${monthRu(d.month)}`} testId="leaderboard-panel">
      <div className="flex flex-wrap items-center gap-3 mb-4">
        <Trophy className="w-5 h-5 text-[#eab308]" />
        <p className="text-sm text-neutral-300 flex-1 min-w-[220px]">1-е место по числу друзей, оплативших подписку в этом месяце, получает <b className="text-[#eab308]" data-testid="leaderboard-prize">+{d.prize_days} дней доступа</b>. Итоги подводятся автоматически 1-го числа.</p>
        {d.me && <span className="font-mono text-xs border border-[#3b82f6]/50 px-2 py-1" data-testid="leaderboard-my-place">ваше место: {d.me.place}</span>}
      </div>
      {d.rows.length ? (
        <table className="w-full text-sm font-mono" data-testid="leaderboard-table">
          <thead><tr className="text-[10px] uppercase tracking-wider text-neutral-500 text-left border-b border-[#262626]"><th className="py-2 pl-2 font-normal">#</th><th className="font-normal">Участник</th><th className="text-right pr-2 font-normal">Оплатили</th></tr></thead>
          <tbody>{d.rows.map((r) => <Row key={r.place} r={r} />)}</tbody>
        </table>
      ) : <p className="text-sm text-neutral-500" data-testid="leaderboard-empty">В этом месяце пока никто не привёл оплатившего друга — первое место свободно.</p>}
      {d.me && d.me.place > 10 && <p className="text-xs text-neutral-500 mt-2 font-mono">Вы на {d.me.place}-м месте · оплатили: {d.me.paid}</p>}
      {d.prev && <p className="text-xs text-neutral-500 mt-3" data-testid="leaderboard-prev">Победитель за {monthRu(d.prev.month)}: <span className="text-white">{d.prev.name}</span> — оплативших друзей: {d.prev.paid}.</p>}
    </Panel>
  );
};
