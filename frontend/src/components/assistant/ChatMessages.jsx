import { useEffect, useRef } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { Sparkles } from "lucide-react";

const SUGGEST = [
  "Почему у меня сегодня не было сигналов?",
  "Что делает «Одна сделка на пару»?",
  "Как подключить API Bybit через прокси?",
  "Чем отличаются R-A и R-C?",
];

const Empty = ({ onPick }) => (
  <div className="p-5 space-y-4" data-testid="assistant-empty">
    <div className="flex items-start gap-3">
      <Sparkles className="w-5 h-5 text-[#eab308] shrink-0 mt-0.5" />
      <p className="text-sm text-neutral-300 leading-relaxed">Спросите про любую кнопку, надпись или механику платформы. Я вижу ваши текущие настройки и последние ордера (только чтение, ключи скрыты).</p>
    </div>
    <div className="flex flex-col gap-2">
      {SUGGEST.map((s, i) => (
        <button key={s} data-testid={`assistant-suggest-${i}`} onClick={() => onPick(s)}
          className="text-left text-xs font-mono px-3 py-2 border border-neutral-800 rounded-sm text-neutral-400 hover:border-[#3b82f6] hover:text-white transition-colors duration-200">{s}</button>
      ))}
    </div>
  </div>
);

const Bubble = ({ m, i }) => (
  <div data-testid={`assistant-msg-${i}`} data-role={m.role} className={m.role === "user" ? "flex justify-end" : ""}>
    {m.role === "user" ? (
      <div className="max-w-[85%] bg-[#1e3a8a]/50 border border-[#3b82f6]/40 px-3 py-2 rounded-sm text-sm whitespace-pre-wrap">{m.text}</div>
    ) : (
      <div className="assistant-md text-sm text-neutral-200 leading-relaxed">
        {m.text ? <ReactMarkdown remarkPlugins={[remarkGfm]}>{m.text}</ReactMarkdown> : null}
        {m.pending && !m.text && <span className="inline-flex gap-1" data-testid="assistant-typing">
          {[0, 1, 2].map((d) => <span key={d} className="w-1.5 h-1.5 bg-[#eab308] rounded-full animate-bounce" style={{ animationDelay: `${d * 120}ms` }} />)}
        </span>}
      </div>
    )}
  </div>
);

export const ChatMessages = ({ messages, onPick }) => {
  const end = useRef(null);
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [messages]);
  if (!messages.length) return <Empty onPick={onPick} />;
  return (
    <div className="p-4 space-y-4" data-testid="assistant-messages">
      {messages.map((m, i) => <Bubble key={i} m={m} i={i} />)}
      <div ref={end} />
    </div>
  );
};
