import { useState } from "react";
import { Image } from "lucide-react";
import { BACKEND_URL, PHASE_RU } from "@/lib/api";
import { Panel, RValue } from "@/components/Primitives";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { FullImage } from "@/components/FullImage";

const ST = {
  watching: ["Ждёт H4 FVG", "text-blue-300 border-blue-500/40"],
  confirmed: ["H4 FVG есть", "text-emerald-300 border-emerald-500/40"],
  expired: ["Без FVG", "text-neutral-500 border-neutral-700"],
};
const dt = (t) => new Date(t * 1000).toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
const fp = (p) => p == null ? "—" : Number(p.toPrecision(6));

const TR_ST = { open: "в позиции", tp: "тейк", sl: "стоп", timeout: "по времени", no_target: "нет цели", no_stop: "нет стопа", no_lot: "пропущена (мин. лот)" };
const TradeCell = ({ tr, user }) => {
  if (!tr) return <span className="text-neutral-600">—</span>;
  if (!tr.rr) return <span className="text-neutral-600">{TR_ST[tr.status]}</span>;
  return (
    <span title={`вход ${fp(tr.entry)} · стоп ${fp(tr.sl)} · тейк ${fp(tr.tp)} (${tr.tp_label})`}>
      <span className={tr.direction === "long" ? "text-emerald-400" : "text-red-400"}>{tr.direction === "long" ? "L" : "S"}</span>
      {" "}1:{tr.rr} · {TR_ST[tr.status]}{tr.result_r != null && <> <RValue r={tr.result_r} /></>}
      {user === "entered" && <span className="ml-1 text-[#c084fc]">● вошёл</span>}
    </span>
  );
};

export const BreakoutTable = ({ items }) => {
  const [show, setShow] = useState(null);
  const [full, setFull] = useState(false);
  return (
    <Panel title={`Пробои W фракталов · ${items.length}`} testId="breakout-events">
      {items.length === 0 ? <div className="text-sm text-neutral-500">Пробоев пока не было. Сигналы появятся на закрытии H4 свечи, когда цена фитилём проколет неснятый недельный фрактал.</div> : (
        <div className="overflow-x-auto scroll-thin">
          <table className="w-full text-sm">
            <thead><tr className="text-[11px] uppercase tracking-wider text-neutral-500 text-left">
              <th className="py-1 font-normal">Свеча H4</th><th className="font-normal">Инструмент</th><th className="font-normal">Пробой</th>
              <th className="font-normal">Фаза</th><th className="font-normal">Сценарий</th><th className="font-normal">Цель</th>
              <th className="font-normal">Статус</th><th className="font-normal">Сделка</th><th className="font-normal text-right">График</th>
            </tr></thead>
            <tbody>{items.map((e) => {
              const [l, c] = ST[e.status] || [e.status, ""];
              return (
                <tr key={e.id} data-testid={`breakout-row-${e.id}`} className="border-t border-[#1a1a1a] hover:bg-[#111] transition-colors">
                  <td className="py-2 font-mono text-xs">{dt(e.bar_t)}</td>
                  <td>{e.name}</td>
                  <td className={`font-mono text-xs ${e.side === "up" ? "text-emerald-400" : "text-red-400"}`}>{e.side === "up" ? "↑" : "↓"} {fp(e.level)}</td>
                  <td className="text-xs">{PHASE_RU[e.phase?.phase] || e.phase?.phase}{e.phase?.bias === "up" ? " ↑" : e.phase?.bias === "down" ? " ↓" : ""}</td>
                  <td className="text-xs" title={e.why}>{e.kind === "continuation" ? "Продолжение" : "Ложный пробой"} {e.arrow}</td>
                  <td className="font-mono text-xs">{e.target ? `${e.target.label} ${fp(e.target.price)}` : "—"}</td>
                  <td><span className={`font-mono text-[10px] uppercase px-1.5 py-0.5 border ${c}`}>{l}</span></td>
                  <td className="font-mono text-[11px] whitespace-nowrap" data-testid={`breakout-trade-${e.id}`}><TradeCell tr={e.trade} user={e.user} /></td>
                  <td className="text-right space-x-2 whitespace-nowrap">
                    <button data-testid={`breakout-chart-${e.id}`} onClick={() => setShow({ e, stage: "break" })} className="inline-flex items-center gap-1 text-xs text-neutral-400 hover:text-white"><Image className="w-3.5 h-3.5" />пробой</button>
                    {e.fvg && <button data-testid={`breakout-fvg-chart-${e.id}`} onClick={() => setShow({ e, stage: "fvg" })} className="text-xs text-[#60a5fa] hover:text-white">FVG</button>}
                  </td>
                </tr>
              );
            })}</tbody>
          </table>
        </div>
      )}
      <Dialog open={!!show} onOpenChange={(o) => !o && setShow(null)}>
        <DialogContent className="max-w-5xl bg-[#0a0a0a] border-[#262626]" data-testid="breakout-chart-dialog">
          <DialogHeader><DialogTitle>{show?.e.name} · {show?.stage === "fvg" ? "первый H4 FVG" : "пробой W фрактала"}</DialogTitle></DialogHeader>
          {show && <img alt="chart" data-testid="breakout-chart-img" title="Открыть на весь экран" onClick={() => setFull(true)} className="w-full cursor-zoom-in" src={`${BACKEND_URL}/api/breakouts/${encodeURIComponent(show.e.id)}/chart.png?stage=${show.stage}`} />}
          {show && full && <FullImage testId="breakout-chart-full" src={`${BACKEND_URL}/api/breakouts/${encodeURIComponent(show.e.id)}/chart.png?stage=${show.stage}`} title={show.e.name} onClose={() => setFull(false)} />}
          {show && <p className="text-xs text-neutral-400">{show.e.why}</p>}
        </DialogContent>
      </Dialog>
    </Panel>
  );
};
