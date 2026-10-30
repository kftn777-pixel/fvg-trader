import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import { api, errMsg, fmtDate } from "@/lib/api";
import { Panel } from "@/components/Primitives";
import { GuardControls } from "@/components/stats/MarginGuard";

const KIND = { skip: ["пропуск", "text-amber-300"], close: ["закрыта", "text-red-300"], replace: ["замена", "text-sky-300"] };
const num = (v) => Number(v).toLocaleString("ru-RU", { maximumFractionDigits: 0 });

const Live = ({ l, pct }) => !l
  ? <p className="text-xs text-amber-300" data-testid="at-guard-nodata">Нет свежих данных от советника MT5 — пока он не на связи, сигналы уходят без проверки маржи.</p>
  : (
    <div className="font-mono text-xs text-neutral-300" data-testid="at-guard-live">
      Сейчас на счёте: запас до Margin Call <span className={l.dist < pct ? "text-red-400 font-semibold" : "text-emerald-400 font-semibold"} data-testid="at-guard-dist">{l.dist}%</span>
      <span className="text-neutral-500"> · эквити {num(l.equity)} {l.cur} · маржа {num(l.used)} · уровень маржи {l.level ?? "—"}% · MC {l.mc}% · плечо 1:{l.lev}</span>
    </div>
  );

const Log = ({ rows }) => rows.length ? (
  <div className="max-h-56 overflow-y-auto scroll-thin space-y-1" data-testid="at-guard-log">
    {rows.map((x, i) => (
      <div key={`${x.at}-${i}`} className="text-xs flex gap-3">
        <span className="font-mono text-neutral-500 shrink-0">{fmtDate(x.at)}</span>
        <span className={`shrink-0 w-16 ${KIND[x.kind]?.[1]}`}>{KIND[x.kind]?.[0]}</span>
        <span className="font-mono text-white shrink-0">{x.symbol}</span>
        <span className="text-neutral-400">{x.note}</span>
      </div>
    ))}
  </div>
) : <p className="text-xs text-neutral-600" data-testid="at-guard-log-empty">Защита ещё не срабатывала.</p>;

export const LiveGuard = () => {
  const [g, setG] = useState(null);
  const load = useCallback(() => api.get("/autotrade/guard").then((r) => setG(r.data)).catch(() => {}), []);
  useEffect(() => { load(); const id = setInterval(load, 15000); return () => clearInterval(id); }, [load]);
  if (!g) return null;
  const save = async (patch) => {
    const body = { ...g.cfg, ...patch, ...(patch.guard ? { on: true } : {}) };
    try { await api.put("/atsim/margin", body); await load(); toast.success(body.guard ? `Защита: ${body.guard_pct}% · режим сохранён` : "Защита выключена"); } catch (e) { toast.error(errMsg(e)); }
  };
  return (
    <Panel title="Защита от Margin Call" testId="at-guard">
      <div className="space-y-3">
        <GuardControls cfg={g.cfg} save={save} />
        <Live l={g.live} pct={g.pct} />
        <p className="text-[11px] text-neutral-600">Одна настройка с бэктестом (Статистика → «Учитывать маржу»). Проверка при каждом опросе советника MT5: «Не брать новые» — сигнал не отправляется,
          если после входа запас упал бы ниже порога; «Закрывать худшие» — ещё и закрывает позиции (лимитки снимает), первыми — с меньшей суммой R пары и стратегии за весь бэктест;
          «Заменять худшие» — вдобавок закрывает худшие ради нового сигнала с лучшей статистикой. Маржа новых ордеров оценивается по риску и стопу. Каждое срабатывание — сообщением в Telegram. Для Bybit пока не действует.</p>
        <Log rows={g.log} />
      </div>
    </Panel>
  );
};
