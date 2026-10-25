import { useEffect, useState } from "react";
import { MessageCircleQuestion, X, Plus, History, Send, Square } from "lucide-react";
import { useAssistant } from "./useAssistant";
import { ChatMessages } from "./ChatMessages";
import { ChatSessions } from "./ChatSessions";

const HeadBtn = ({ id, title, onClick, active, children }) => (
  <button data-testid={id} title={title} onClick={onClick}
    className={`p-1.5 rounded-sm transition-colors duration-200 ${active ? "text-white bg-neutral-800" : "text-neutral-400 hover:text-white"}`}>{children}</button>
);

const Composer = ({ busy, onSend, onStop }) => {
  const [text, setText] = useState("");
  const submit = () => { if (text.trim()) { onSend(text); setText(""); } };
  return (
    <div className="border-t border-[#262626] p-3 flex gap-2 items-end">
      <textarea data-testid="assistant-input" value={text} onChange={(e) => setText(e.target.value)} rows={2} placeholder="Ваш вопрос…"
        onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); submit(); } }}
        className="flex-1 resize-none bg-[#0a0a0a] border border-neutral-800 focus:border-[#3b82f6] outline-none rounded-sm px-3 py-2 text-sm" />
      {busy
        ? <button data-testid="assistant-stop" onClick={onStop} title="Остановить" className="p-2.5 border border-neutral-700 rounded-sm hover:border-red-500 text-red-400"><Square className="w-4 h-4" /></button>
        : <button data-testid="assistant-send" onClick={submit} disabled={!text.trim()} title="Отправить" className="p-2.5 bg-[#3b82f6] hover:bg-[#2563eb] disabled:opacity-40 rounded-sm text-white transition-colors duration-200"><Send className="w-4 h-4" /></button>}
    </div>
  );
};

export const AssistantWidget = () => {
  const [open, setOpen] = useState(false);
  const [showHist, setShowHist] = useState(false);
  const a = useAssistant();

  useEffect(() => {
    const h = (e) => { setOpen(true); setShowHist(false); if (e.detail?.text) a.send(e.detail.text, e.detail.fresh); };
    window.addEventListener("fvg:ask", h);
    return () => window.removeEventListener("fvg:ask", h);
  }, [a]);

  return (
    <>
      {open && (
        <div data-testid="assistant-panel" className="fixed z-50 bottom-24 right-6 w-[min(460px,calc(100vw-2rem))] h-[min(680px,calc(100vh-10rem))] flex flex-col bg-[#111111]/95 backdrop-blur-xl border border-[#262626] rounded-sm shadow-2xl animate-in fade-in slide-in-from-bottom-4 duration-200">
          <div className="flex items-center gap-2 px-4 h-12 border-b border-[#262626]">
            <span className="w-2 h-2 bg-[#eab308]" />
            <span className="font-display font-bold text-sm tracking-tight">ИИ-помощник</span>
            <div className="ml-auto flex items-center gap-1">
              <HeadBtn id="assistant-history-toggle" title="Прошлые диалоги" active={showHist} onClick={() => { setShowHist(!showHist); a.loadSessions(); }}><History className="w-4 h-4" /></HeadBtn>
              <HeadBtn id="assistant-new-chat" title="Новый диалог" onClick={() => { a.open(null); setShowHist(false); }}><Plus className="w-4 h-4" /></HeadBtn>
              <HeadBtn id="assistant-close" title="Закрыть" onClick={() => setOpen(false)}><X className="w-4 h-4" /></HeadBtn>
            </div>
          </div>
          <div className="flex-1 overflow-y-auto scroll-thin">
            {showHist
              ? <ChatSessions sessions={a.sessions} current={a.sid} onRemove={a.remove} onOpen={(id) => { a.open(id); setShowHist(false); }} />
              : <ChatMessages messages={a.messages} onPick={a.send} />}
          </div>
          {!showHist && <Composer busy={a.busy} onSend={a.send} onStop={a.stop} />}
        </div>
      )}
      <button data-testid="assistant-fab" onClick={() => setOpen(!open)} title="ИИ-помощник"
        className="fixed z-50 bottom-6 right-6 w-14 h-14 flex items-center justify-center bg-[#eab308] hover:bg-[#facc15] text-black rounded-full shadow-lg hover:scale-105 transition-transform duration-200">
        {open ? <X className="w-6 h-6" /> : <MessageCircleQuestion className="w-6 h-6" />}
      </button>
    </>
  );
};
