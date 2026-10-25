import { Trash2 } from "lucide-react";
import { fmtDate } from "@/lib/api";

export const ChatSessions = ({ sessions, current, onOpen, onRemove }) => (
  <div className="p-3 space-y-1" data-testid="assistant-sessions">
    {!sessions.length && <p className="text-xs text-neutral-500 p-3">Прошлых диалогов пока нет.</p>}
    {sessions.map((s) => (
      <div key={s.id} className={`group flex items-center gap-2 px-3 py-2 border rounded-sm transition-colors duration-200 ${s.id === current ? "border-[#3b82f6]" : "border-transparent hover:border-neutral-800"}`}>
        <button data-testid={`assistant-session-${s.id}`} onClick={() => onOpen(s.id)} className="flex-1 text-left min-w-0">
          <div className="text-sm text-neutral-200 truncate">{s.title}</div>
          <div className="text-[10px] font-mono text-neutral-500">{fmtDate(s.updated_at)}</div>
        </button>
        <button data-testid={`assistant-session-delete-${s.id}`} onClick={() => onRemove(s.id)} title="Удалить диалог"
          className="opacity-100 md:opacity-0 md:group-hover:opacity-100 text-neutral-500 hover:text-red-400 transition-opacity duration-200"><Trash2 className="w-3.5 h-3.5" /></button>
      </div>
    ))}
  </div>
);
