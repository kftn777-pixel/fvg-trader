import { useCallback, useEffect, useState } from "react";
import { Target } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg } from "@/lib/api";
import { Switch } from "@/components/ui/switch";
import { Checkbox } from "@/components/ui/checkbox";

const ALL = [["S1", "S1"], ["S2", "S2"], ["S3", "S3"], ["R-A", "R-A"], ["R-C", "R-C"], ["BO", "Пробой W"]];
const sg = (x) => `${x > 0 ? "+" : ""}${x}R`;
const usd = (v) => `${Number(v).toLocaleString("ru-RU", { maximumFractionDigits: 0 })} $`;

export const WTarget = () => {
  const [w, setW] = useState(null);
  const load = useCallback(() => api.get("/autotrade/wtp").then((r) => setW(r.data)).catch(() => {}), []);
  useEffect(() => { load(); }, [load]);
  if (!w) return null;
  const save = async (patch, msg) => { try { await api.put("/autotrade/config", patch); toast(msg); await load(); } catch (e) { toast.error(errMsg(e)); } };
  const flip = (k, v) => {
    const next = v ? [...new Set([...w.strats, k])] : w.strats.filter((x) => x !== k);
    if (!next.length) return toast.error("Оставьте хотя бы одну стратегию");
    return save({ wtp_strats: next }, "Стратегии для W цели сохранены");
  };
  return (
    <div className="space-y-2 border border-[#1f1f1f] bg-[#0d0d0d] p-3" data-testid="at-wtp">
      <label className="flex items-center gap-2 text-sm text-white">
        <Switch data-testid="at-wtp-switch" checked={w.on} onCheckedChange={(v) => save({ wtp: v }, v ? "Цель — W фрактал: включено" : "Цель — W фрактал: выключено")} />
        <Target className="w-4 h-4 text-violet-300" />Цель — W фрактал (принудительно)
      </label>
      <div className="flex flex-wrap items-center gap-4">
        {ALL.map(([k, label]) => (
          <label key={k} className="flex items-center gap-2 text-xs text-neutral-300">
            <Checkbox data-testid={`at-wtp-strat-${k}`} checked={w.strats.includes(k)} onCheckedChange={(v) => flip(k, !!v)} />{label}
          </label>
        ))}
      </div>
      <p className="text-[11px] text-neutral-500">Тейк отмеченных стратегий переносится на ближайший неснятый W фрактал по ходу сделки. Нет фрактала или он ближе 1R — остаётся прежний тейк. Сетка закрытия считается уже от нового тейка.</p>
      <div className="font-mono text-xs text-neutral-300" data-testid="at-wtp-stats">
        W фрактал найден у {w.with_w} сделок бэктеста{w.on ? ` · заменено ${w.changed} · сумма R ${sg(w.gain_r)}` : ""}
        {w.on && w.final_off != null && <> · «Как в автоторговле» <span className={w.final >= w.final_off ? "text-emerald-400" : "text-red-400"}>{usd(w.final)}</span> против {usd(w.final_off)} без W цели</>}
      </div>
    </div>
  );
};
