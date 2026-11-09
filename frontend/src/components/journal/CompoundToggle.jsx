import { useEffect, useState } from "react";
import { TrendingUp } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg } from "@/lib/api";
import { Switch } from "@/components/ui/switch";

const usd = (v) => `${Number(v).toLocaleString("ru-RU", { maximumFractionDigits: 0 })} $`;

export const CompoundToggle = ({ onChange, source }) => {
  const [b, setB] = useState(null);
  useEffect(() => { api.get("/money/basis").then((r) => setB(r.data)).catch(() => {}); }, []);
  if (!b) return null;
  const flip = async (on) => {
    try { setB((await api.put("/money/compound", { on })).data); onChange?.(); } catch (e) { toast.error(errMsg(e)); }
  };
  const live = b.live.src === "mt5" ? `счёт MT5 ${usd(b.live.now)}` : `расчётный ${usd(b.live.now)} (старт ${usd(b.live.start)}, закрытых живых сделок: ${b.live.trades})`;
  const full = b.on ? `${b.risk_pct}% от баланса на момент входа · бэктест — баланс «Как в автоторговле» · живые: ${live}` : `фиксированно ${usd(b.deposit * b.risk_pct / 100)} на сделку (${usd(b.deposit)} × ${b.risk_pct}%)`;
  return (
    <label title={full} className="flex items-center gap-2 border border-[#262626] bg-[#0d0d0d] h-9 px-3 cursor-pointer" data-testid="journal-compound">
      <Switch data-testid="journal-compound-toggle" checked={b.on} onCheckedChange={flip} />
      <TrendingUp className={`w-3.5 h-3.5 ${b.on ? "text-emerald-400" : "text-neutral-600"}`} />
      <span className="text-xs text-white">$ с ростом баланса</span>
      <span className="text-[11px] font-mono text-neutral-500 whitespace-nowrap" data-testid="journal-compound-basis">
        {b.on ? (source === "backtest" ? `${b.risk_pct}% баланса «Как в автоторговле» (старт ${usd(b.deposit)})` : source === "live" ? `${b.risk_pct}% · ${b.live.src === "mt5" ? "счёт MT5" : "расчётный баланс"} ${usd(b.live.now)}` : `${b.risk_pct}% баланса · живые ${usd(b.live.now)}`) : `фикс. ${usd(b.deposit * b.risk_pct / 100)} на сделку`}
      </span>
    </label>
  );
};
