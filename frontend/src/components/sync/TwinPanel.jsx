import { useCallback, useEffect, useState } from "react";
import { Copy, RefreshCw, Undo2 } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg, fmtDate } from "@/lib/api";
import { Panel } from "@/components/Primitives";
import { useAuth } from "@/context/AuthContext";

const btn = "flex items-center gap-2 h-9 px-3 text-xs rounded-sm border border-[#262626] hover:border-neutral-500 disabled:opacity-40 transition-colors duration-150";
const Row = ({ k, v, testId, tone = "text-neutral-200" }) => (
  <div className="flex gap-3 text-xs"><span className="w-44 shrink-0 text-neutral-500">{k}</span><span className={`font-mono ${tone}`} data-testid={testId}>{v}</span></div>
);

const lastText = (l) => (l.ok ? `${fmtDate(l.at)} · с сайта ${l.pulled} записей, на сайт ${l.pushed} · ${l.secs} с` : `${fmtDate(l.at)} · ошибка: ${l.error}`);

export const TwinPanel = () => {
  const { user } = useAuth();
  const [st, setSt] = useState(null);
  const load = useCallback(() => api.get("/admin/twin/status").then((r) => setSt(r.data)).catch(() => setSt(null)), []);
  useEffect(() => { if (user?.role === "admin") load(); }, [user, load]);
  useEffect(() => { if (!st?.running) return undefined; const t = setInterval(load, 3000); return () => clearInterval(t); }, [st?.running, load]);
  if (!st) return null;
  const act = (fn, ok) => fn().then((r) => { toast.success(ok(r.data)); load(); }).catch((e) => toast.error(errMsg(e)));
  const same = st.site && st.site.build === st.build;
  const role = !st.configured ? "не настроено" : st.preview ? "превью (ведёт копирование)" : "сайт (принимает настройки из превью)";
  return (
    <Panel title="Близнецы: превью ↔ сайт" testId="twin-panel">
      <p className="text-xs text-neutral-500 mb-4">При каждой публикации превью и сайт становятся одинаковыми: настройки, правила, бэктест и наборы — из превью, пользователи, оплаты, живые сделки и ордера — с сайта. Дальше каждый живёт сам. Реальные счета Bybit торгует только сайт.</p>
      <div className="space-y-1.5 mb-4">
        <Row k="Эта копия" v={role} testId="twin-role" />
        {st.site_url && <Row k="Сайт" v={st.site_url} testId="twin-site-url" />}
        <Row k="Версия кода" v={st.preview && st.site ? `превью ${st.build} · сайт ${st.site.build}${same ? " — одинаковые" : " — сайт ещё не опубликован с этой версией"}` : st.build || "—"} testId="twin-builds" tone={same || !st.preview ? "text-neutral-200" : "text-amber-300"} />
        {st.running && <Row k="Сейчас" v={`копирование: ${st.stage}…`} testId="twin-running" tone="text-sky-300" />}
        {st.last && <Row k="Последнее копирование" v={lastText(st.last)} testId="twin-last" tone={st.last.ok ? "text-emerald-300" : "text-red-300"} />}
        {st.synced_at && <Row k="Одинаковы с" v={`${fmtDate(st.synced_at)} (версия ${st.synced})`} testId="twin-synced" />}
        {st.error && !st.running && <Row k="Связь" v={st.error} testId="twin-error" tone="text-red-300" />}
      </div>
      <div className="flex flex-wrap gap-2">
        {st.preview && <button className={btn} data-testid="twin-run-button" disabled={st.running} onClick={() => act(() => api.post("/admin/twin/run"), () => "Копирование запущено")}><Copy className="w-3.5 h-3.5" />Сделать близнецами сейчас</button>}
        {st.backup_at && <button className={btn} data-testid="twin-restore-button" disabled={st.running} onClick={() => window.confirm("Вернуть данные, какими они были до последнего копирования?") && act(() => api.post("/admin/twin/restore"), () => "Возвращено как было")}><Undo2 className="w-3.5 h-3.5" />Вернуть как было ({fmtDate(st.backup_at)})</button>}
        <button className={btn} data-testid="twin-refresh-button" onClick={load}><RefreshCw className="w-3.5 h-3.5" />Обновить</button>
      </div>
    </Panel>
  );
};
