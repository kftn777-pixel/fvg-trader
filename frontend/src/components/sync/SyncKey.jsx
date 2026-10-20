import { useState } from "react";
import { Copy, KeyRound } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg, BACKEND_URL } from "@/lib/api";

const btn = "flex items-center gap-1.5 h-8 px-3 text-xs rounded-sm border border-[#262626] hover:border-neutral-500 transition-colors";

const copy = (v, what) => navigator.clipboard.writeText(v).then(() => toast.success(`${what} скопирован`), () => toast.error("Не удалось скопировать — выделите текст вручную"));

const Row = ({ label, value, onCopy, testId, children }) => (
  <div className="flex items-center gap-2 text-xs">
    <span className="w-14 text-neutral-500">{label}</span>
    <code data-testid={testId} className="flex-1 min-w-0 truncate font-mono text-sky-300 bg-[#0e0e0e] border border-[#1f1f1f] px-2 py-1 select-all">{value}</code>
    {children}
    <button data-testid={`${testId}-copy`} onClick={onCopy} className="text-neutral-500 hover:text-white" title="Скопировать"><Copy className="w-3.5 h-3.5" /></button>
  </div>
);

export const SyncKey = ({ st, onChange }) => {
  const [show, setShow] = useState(false);
  const act = async (fn, msg) => { try { const r = await fn(); onChange(r.data); toast.success(msg); } catch (e) { toast.error(errMsg(e)); } };
  return (
    <div className="border border-[#262626] p-4 space-y-3" data-testid="sync-source">
      <div className="text-[11px] uppercase tracking-[0.12em] text-neutral-500">Эта установка — источник</div>
      <Row label="Адрес" value={BACKEND_URL} testId="sync-own-url" onCopy={() => copy(BACKEND_URL, "Адрес")} />
      {st.key ? (
        <>
          <Row label="Ключ" value={show ? st.key : "•".repeat(20)} testId="sync-key" onCopy={() => copy(st.key, "Ключ")}>
            <button data-testid="sync-key-show" onClick={() => setShow(!show)} className="text-neutral-500 hover:text-white">{show ? "скрыть" : "показать"}</button>
          </Row>
          <div className="flex gap-2">
            <button data-testid="sync-key-regen" className={btn} onClick={() => act(() => api.post("/sync/key"), "Новый ключ создан — старый больше не работает")}>Заменить ключ</button>
            <button data-testid="sync-key-off" className={`${btn} text-red-300 border-red-500/40`} onClick={() => act(() => api.delete("/sync/key"), "Доступ по ключу отключён")}>Отключить</button>
          </div>
        </>
      ) : (
        <button data-testid="sync-key-create" className={`${btn} border-[#3b82f6]/60 text-sky-300`} onClick={() => act(() => api.post("/sync/key"), "Ключ доступа создан")}>
          <KeyRound className="w-3.5 h-3.5" />Создать ключ доступа</button>
      )}
      <p className="text-[11px] text-neutral-500">Введите этот адрес и ключ на другой установке — она заберёт отсюда выбранные разделы. Ключ даёт только чтение; токены Telegram, OANDA, советника и сам ключ не передаются.</p>
    </div>
  );
};
