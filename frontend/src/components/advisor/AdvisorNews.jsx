import { useEffect, useState } from "react";
import { api, fmtDate } from "@/lib/api";
import { Panel } from "@/components/Primitives";

const now = () => new Date().toISOString();

const Ev = ({ e }) => (
  <li className="grid grid-cols-[92px_38px_1fr] gap-2 text-xs">
    <span className="font-mono text-neutral-500">{fmtDate(e.at)}</span>
    <span className={`font-mono ${e.imp === "high" ? "text-red-300" : "text-amber-300"}`}>{e.ccy}</span>
    <span className={e.at < now() ? "text-neutral-400" : "text-neutral-200"}>{e.title}
      <span className="font-mono text-neutral-600"> {e.actual != null ? `факт ${e.actual}${e.unit} · ` : ""}прогноз {e.forecast ?? "—"}{e.unit} · пред. {e.previous ?? "—"}{e.unit}</span>
    </span>
  </li>
);

export const AdvisorNews = () => {
  const [d, setD] = useState(null);
  useEffect(() => { api.get("/advisor/news").then((r) => setD(r.data)).catch(() => setD([])); }, []);
  if (!d || !d.length) return null;
  return (
    <Panel title="Новости по открытым инструментам" testId="advisor-news">
      <div className="grid lg:grid-cols-2 gap-6">
        {d.map((x) => (
          <div key={x.symbol} className="space-y-3" data-testid={`advisor-news-${x.symbol}`}>
            <div className="font-mono font-bold text-white">{x.symbol}</div>
            <ul className="space-y-1.5">{x.calendar.length ? x.calendar.slice(-10).map((e, i) => <Ev key={i} e={e} />) : <li className="text-xs text-neutral-600">важных событий в календаре нет</li>}</ul>
            <ul className="space-y-1 border-t border-[#1a1a1a] pt-2">{x.headlines.map((h, i) => (
              <li key={i} className="text-xs text-neutral-400"><span className="font-mono text-neutral-600">{fmtDate(h.at)} </span>{h.title}</li>
            ))}</ul>
          </div>
        ))}
      </div>
    </Panel>
  );
};
