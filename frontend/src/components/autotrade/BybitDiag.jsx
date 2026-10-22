import { useState } from "react";
import { ClipboardCopy, Stethoscope } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg } from "@/lib/api";

const ENV = { demo: "демо", real: "реальный" };
const ROUTE = { direct: "Напрямую с сервера приложения", proxy: "Через прокси" };

const copy = async (text) => {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    const t = document.createElement("textarea");
    t.value = text;
    document.body.appendChild(t);
    t.select();
    document.execCommand("copy");
    t.remove();
  }
  toast.success("Отчёт скопирован — пароль и ключи в нём скрыты");
};

const Probe = ({ x }) => {
  const ok = x.status === 200 && x.ret_code === 0;
  return (
    <div className="border-t border-[#1a1a1a] py-1.5" data-testid={`bb-diag-probe-${x.env}-${x.signed ? "key" : "public"}`}>
      <div className="flex flex-wrap gap-x-3 gap-y-0.5 font-mono">
        <span className="text-neutral-300">{ENV[x.env]}{x.signed ? " · ключ" : " · публичный"}</span>
        <span className={x.error ? "text-red-300" : ok ? "text-emerald-400" : "text-amber-300"}>{x.error ? "ошибка" : `HTTP ${x.status}`}</span>
        {x.ret_code != null && <span className={x.ret_code === 0 ? "text-emerald-400" : "text-amber-300"}>retCode {x.ret_code}{x.ret_msg ? ` ${x.ret_msg}` : ""}</span>}
        <span className="text-neutral-500">{x.ms} мс</span>
        {x.headers?.["x-cache"] && <span className="text-neutral-500">{x.headers["x-cache"]}{x.headers["x-amz-cf-pop"] ? ` · ${x.headers["x-amz-cf-pop"]}` : ""}</span>}
      </div>
      {x.error && <div className="text-red-300/80 break-all">{x.error}</div>}
      {!x.error && !ok && x.body && <div className="text-neutral-500 break-all">{x.body}</div>}
    </div>
  );
};

const Route = ({ r }) => (
  <div className="border border-[#262626] p-2" data-testid={`bb-diag-route-${r.name}`}>
    <div className="text-neutral-300 mb-1">{ROUTE[r.name]}
      <span className="font-mono text-neutral-500"> · {r.ip.ip ? `IP ${r.ip.ip} · ${r.ip.country || "?"}${r.ip.city ? ` · ${r.ip.city}` : ""}` : `IP не определён (${r.ip.error})`}</span>
    </div>
    {r.probes.map((x) => <Probe key={`${x.env}-${x.signed}`} x={x} />)}
  </div>
);

export const BybitDiag = () => {
  const [d, setD] = useState(null);
  const [busy, setBusy] = useState(false);
  const run = async () => {
    setBusy(true);
    try { setD((await api.post("/autotrade/bybit/diag")).data); } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  return (
    <div className="space-y-2 text-xs" data-testid="bb-diag">
      <div className="flex flex-wrap gap-2">
        <button data-testid="bb-diag-run" disabled={busy} onClick={run} className="flex items-center gap-1.5 h-9 px-3 text-xs border border-[#262626] hover:border-neutral-500 disabled:opacity-40">
          <Stethoscope className="w-3.5 h-3.5" />{busy ? "Диагностика…" : "Диагностика соединения"}</button>
        {d && <button data-testid="bb-diag-copy" onClick={() => copy(d.report)} className="flex items-center gap-1.5 h-9 px-3 text-xs border border-[#262626] hover:border-neutral-500">
          <ClipboardCopy className="w-3.5 h-3.5" />Скопировать отчёт</button>}
      </div>
      {d && <>
        <ul data-testid="bb-diag-verdict" className={`border p-2 space-y-0.5 ${d.ok ? "border-emerald-500/50 text-emerald-300" : "border-amber-500/50 text-amber-200"}`}>
          {d.verdict.map((v) => <li key={v}>{v}</li>)}
        </ul>
        {Object.values(d.routes).map((r) => <Route key={r.name} r={r} />)}
      </>}
    </div>
  );
};
