import { useCallback, useEffect, useState } from "react";
import { api, fmtPrice, fmtDate, stratLabel } from "@/lib/api";
import { Panel } from "@/components/Primitives";
import { CloseTradeButton } from "@/components/CloseTradeButton";
import { ChartGridButton } from "@/components/autotrade/ChartGridButton";
import { OddsCells, PosActions, ODDS_HEAD, SizeCells, SIZE_HEAD } from "@/components/positions/PosOdds";
import { RankCells, RevCell, VerdictCell, RANK_HEAD } from "@/components/positions/RankCells";
import { PostTpCell, POST_HEAD } from "@/components/positions/PostTpCell";

const SRC = { mt5: "MT5", bybit: "Bybit", calc: "≈ R×риск" };
const money = (v) => (v == null ? "—" : `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toLocaleString("ru-RU", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} $`);
const tone = (v) => (v > 0 ? "text-emerald-400" : v < 0 ? "text-red-400" : "text-neutral-400");
const r = (v) => (v == null ? "—" : `${v > 0 ? "+" : ""}${v}R`);

export const OpenPositions = ({ testId = "open-positions", onOpen, tick, onChange }) => {
  const [d, setD] = useState(null);
  const load = useCallback(() => api.get("/positions/open").then((x) => setD(x.data)).catch(() => {}), []);
  useEffect(() => {
    load();
    const id = setInterval(load, 30000);
    return () => clearInterval(id);
  }, [load, tick]);
  return (
    <Panel testId={testId} title={`Открытые сделки в позиции · ${d?.n ?? "…"}`}
      right={d && <span className="font-mono text-sm" data-testid={`${testId}-total`}>доход: <b className={tone(d.total_usd)}>{money(d.total_usd)}</b> <span className={tone(d.total_r)}>{r(d.total_r)}</span></span>}>
      {!d && <div className="text-xs text-neutral-500">Загрузка цен…</div>}
      {d && !d.n && <div className="text-sm text-neutral-500" data-testid={`${testId}-empty`}>Сейчас нет открытых сделок.</div>}
      {d?.n > 0 && (
        <div className="overflow-x-auto scroll-thin max-h-80">
          <table className="w-full text-sm" data-testid={`${testId}-table`}>
            <thead><tr className="text-left text-[10px] uppercase tracking-[0.12em] text-neutral-500 border-b border-[#262626]">
              {["Вход", "Пара", ...RANK_HEAD, "Стратегия", "Напр.", "Цена входа", "Сейчас", "Доход R", "Доход $", ...SIZE_HEAD, ...ODDS_HEAD.slice(1), "Разворот после встречного", "Совет", POST_HEAD, "Источник $", ""].map((h) => <th key={h} className="px-2 py-2 font-medium whitespace-nowrap">{h}</th>)}
            </tr></thead>
            <tbody>
              {d.rows.map((p, i) => (
                <tr key={p.id} data-testid={`${testId}-row-${i}`} onClick={() => onOpen?.(p)} className={`border-b border-[#1a1a1a] ${onOpen ? "cursor-pointer hover:bg-[#1a1a1a]" : ""}`}>
                  <td className="px-2 py-1.5 font-mono text-xs text-neutral-400 whitespace-nowrap">{fmtDate(p.setup_time)}</td>
                  <td className="px-2 py-1.5 font-mono text-xs font-bold sticky left-0 z-10 bg-[#111111]">{p.symbol}</td>
                  <RankCells k={p.rank} testId={`${testId}-rank-${i}`} />
                  <td className="px-2 py-1.5 font-mono text-xs">{stratLabel(p.strategy)}</td>
                  <td className={`px-2 py-1.5 font-mono text-xs ${p.direction === "long" ? "text-emerald-400" : "text-red-400"}`}>{p.direction === "long" ? "L" : "S"}</td>
                  <td className="px-2 py-1.5 font-mono text-xs">{fmtPrice(p.entry, p.symbol)}</td>
                  <td className="px-2 py-1.5 font-mono text-xs">{fmtPrice(p.price, p.symbol)}</td>
                  <td className={`px-2 py-1.5 font-mono text-xs ${tone(p.float_r)}`}>{r(p.float_r)}</td>
                  <td className={`px-2 py-1.5 font-mono text-xs font-semibold ${tone(p.float_usd)}`} data-testid={`${testId}-usd-${i}`}>{money(p.float_usd)}
                    {p.realized_usd != null && <span className="block text-[10px] font-normal text-neutral-500">уже закрыто частями {money(p.realized_usd)}</span>}</td>
                  <SizeCells s={p.size} ptp={p.odds?.p_tp} testId={`${testId}-size-${i}`} />
                  <OddsCells o={p.odds} skipTp testId={`${testId}-odds-${i}`} />
                  <RevCell k={p.rank} dir={p.direction} testId={`${testId}-rev-${i}`} />
                  <VerdictCell v={p.rank?.verdict} p={p} testId={`${testId}-verdict-${i}`} />
                  <PostTpCell s={p.post} p={p} testId={`${testId}-posttp-${i}`} />
                  <td className="px-2 py-1.5 text-[10px] uppercase tracking-wider text-neutral-500" title={p.usd_src === "calc" ? `расчёт: доход в R × риск ${d.risk_usd} $` : "плавающая прибыль со счёта"}>{SRC[p.usd_src]}{p.in_broker ? "" : " · не у брокера"}</td>
                  <td className="px-2 py-1.5"><div className="flex items-center gap-1">
                    <PosActions p={p} onDone={load} testId={`${testId}-act-${i}`} />
                    <ChartGridButton oid={p.oid} symbol={p.symbol} disabled={!p.oid} testId={`${testId}-cgrid-${i}`} onDone={load}
                      title={p.oid ? (p.cgrid ? "Сетка по графику уже выставлена — пересчитать" : "Закрыть частями в зоне разворота по истории") : "Нет позиции у брокера — сетку выставить некуда"} />
                    <CloseTradeButton p={p} onDone={() => { load(); onChange?.(); }} testId={`${testId}-close-${i}`} /></div></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
};
