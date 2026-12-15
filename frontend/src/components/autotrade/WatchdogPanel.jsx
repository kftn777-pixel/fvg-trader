import { useCallback, useEffect, useState } from "react";
import { Sparkles, Wand2 } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg, fmtDate } from "@/lib/api";
import { Panel } from "@/components/Primitives";
import { Switch } from "@/components/ui/switch";
import { Button } from "@/components/ui/button";

const num = (v) => (v == null ? "—" : Number(v).toLocaleString("ru-RU", { maximumFractionDigits: 2 }));
const WHO = { mt5: "советник MT5", bybit: "API Bybit" };

const Conn = ({ c, ex }) => {
  const online = c.at && Date.now() - new Date(c.at).getTime() < 6 * 60000;
  return (
    <div className="text-xs font-mono" data-testid="wd-conn">
      <span className={online ? "text-emerald-400" : "text-red-400"}>{online ? "на связи" : "нет связи"}</span>
      <span className="text-neutral-500"> · {WHO[ex]} · баланс {num(c.balance)} {c.currency || ""} · средства {num(c.equity)}</span>
      {c.error ? <div className="text-amber-300">{c.error}</div> : null}
    </div>
  );
};

const Advice = ({ a }) => (
  <div className="text-xs space-y-2" data-testid="wd-advice">
    <div className="text-neutral-500 font-mono">{fmtDate(a.at)}</div>
    <div className="text-neutral-300 whitespace-pre-wrap leading-relaxed">{a.text}</div>
  </div>
);

export const WatchdogPanel = () => {
  const [d, setD] = useState(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => api.get("/watchdog").then((r) => setD(r.data)).catch(() => {}), []);
  useEffect(() => { load(); const id = setInterval(load, 30000); return () => clearInterval(id); }, [load]);
  if (!d) return null;
  const save = async (patch) => {
    try { const r = await api.put("/watchdog", patch); setD(r.data); toast.success("Настройки наблюдателя сохранены"); } catch (e) { toast.error(errMsg(e)); }
  };
  const ask = async () => {
    setBusy(true);
    try { const r = await api.post("/watchdog/advice"); setD((p) => ({ ...p, advice: [r.data, ...(p.advice || [])] })); toast.success("Совет готов — смотрите ниже и в Telegram"); }
    catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  const last = (d.advice || [])[0];
  return (
    <Panel title="ИИ-наблюдатель 24/7" testId="wd-panel">
      <div className="space-y-3">
        <Conn c={d.connection} ex={d.executor} />
        <div className="flex items-center gap-6 text-xs" data-testid="wd-toggles">
          <label className="flex items-center gap-2"><Switch checked={d.cfg.on} onCheckedChange={(v) => save({ on: v })} data-testid="wd-on" /> следить и исправлять</label>
          <label className="flex items-center gap-2"><Switch checked={d.cfg.advice} onCheckedChange={(v) => save({ advice: v })} data-testid="wd-advice-switch" /> советы ИИ каждые 6 ч</label>
        </div>
        <p className="text-[11px] text-neutral-500" data-testid="wd-desc">
          Круглосуточно проверяет связь с {WHO[d.executor]}, поток ордеров и сигналов; сам исправляет безопасное (зависшие ордера, устаревшие тесты) и
          присылает в Telegram алерты о проблемах и восстановлении. Каждые 6 часов ИИ анализирует состояние системы и присылает советы, как выжать из неё больше прибыли.
        </p>
        <div className="flex items-center gap-3">
          <Button size="sm" variant="outline" onClick={ask} disabled={busy} data-testid="wd-ask" className="gap-2">
            {busy ? <Sparkles className="h-4 w-4 animate-spin" /> : <Wand2 className="h-4 w-4" />} Спросить совет сейчас
          </Button>
          <span className="text-[11px] text-neutral-500">
            {d.state?.last_advice ? `последний совет: ${fmtDate(d.state.last_advice)}` : "советов ещё не было"}
          </span>
        </div>
        {last && <Advice a={last} />}
      </div>
    </Panel>
  );
};
