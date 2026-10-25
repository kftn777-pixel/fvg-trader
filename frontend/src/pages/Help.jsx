import { useEffect, useMemo, useState } from "react";
import { Search, Sparkles, ChevronDown } from "lucide-react";
import { api } from "@/lib/api";

const ask = (text) => window.dispatchEvent(new CustomEvent("fvg:ask", { detail: { text, fresh: true } }));

const Item = ({ it }) => {
  const [open, setOpen] = useState(false);
  return (
    <div className="border border-[#262626] rounded-sm bg-[#0f0f0f]" data-testid={`faq-item-${it.id}`}>
      <button data-testid={`faq-toggle-${it.id}`} onClick={() => setOpen(!open)} className="w-full flex items-center gap-3 px-4 py-3 text-left hover:bg-[#151515] transition-colors duration-200">
        <span className="flex-1 text-sm text-neutral-100">{it.q}</span>
        <ChevronDown className={`w-4 h-4 text-neutral-500 transition-transform duration-200 ${open ? "rotate-180" : ""}`} />
      </button>
      {open && (
        <div className="px-4 pb-4 space-y-3">
          <p className="text-sm text-neutral-400 leading-relaxed" data-testid={`faq-answer-${it.id}`}>{it.a}</p>
          <button data-testid={`faq-ask-ai-${it.id}`} onClick={() => ask(`Расскажи подробнее: ${it.q}`)}
            className="inline-flex items-center gap-2 text-xs font-mono px-3 py-1.5 border border-[#eab308]/50 text-[#eab308] rounded-sm hover:bg-[#eab308] hover:text-black transition-colors duration-200">
            <Sparkles className="w-3.5 h-3.5" />Спросить ИИ подробнее
          </button>
        </div>
      )}
    </div>
  );
};

export default function Help() {
  const [data, setData] = useState({ sections: [], items: [] });
  const [q, setQ] = useState("");
  const [sec, setSec] = useState(null);
  useEffect(() => { api.get("/assistant/faq").then((r) => setData(r.data)); }, []);
  const items = useMemo(() => {
    const s = q.trim().toLowerCase();
    return data.items.filter((it) => (!sec || it.section === sec) && (!s || `${it.q} ${it.a}`.toLowerCase().includes(s)));
  }, [data, q, sec]);
  const chip = (v, label) => (
    <button key={label} data-testid={`faq-section-${label}`} onClick={() => setSec(v)}
      className={`px-3 py-1 text-xs font-mono border rounded-sm transition-colors duration-200 ${sec === v ? "border-[#3b82f6] text-white bg-[#3b82f6]/15" : "border-neutral-800 text-neutral-400 hover:text-white"}`}>{label}</button>
  );
  return (
    <div className="max-w-4xl space-y-6" data-testid="help-page">
      <div>
        <h1 className="font-display font-black text-4xl sm:text-5xl tracking-tight">Вопросы и ответы</h1>
        <p className="text-sm text-neutral-400 mt-2">Как устроена платформа и что делает каждая кнопка. Не нашли ответ — спросите ИИ-помощника.</p>
      </div>
      <div className="flex gap-2">
        <div className="relative flex-1">
          <Search className="w-4 h-4 absolute left-3 top-1/2 -translate-y-1/2 text-neutral-500" />
          <input data-testid="faq-search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Поиск по вопросам…"
            className="w-full bg-[#0a0a0a] border border-neutral-800 focus:border-[#3b82f6] outline-none rounded-sm pl-9 pr-3 py-2.5 text-sm" />
        </div>
        <button data-testid="faq-ask-ai-search" disabled={!q.trim()} onClick={() => ask(q)}
          className="inline-flex items-center gap-2 px-4 text-sm bg-[#eab308] text-black rounded-sm hover:bg-[#facc15] disabled:opacity-40 transition-colors duration-200">
          <Sparkles className="w-4 h-4" />Спросить ИИ
        </button>
      </div>
      <div className="flex flex-wrap gap-2">{chip(null, "Все")}{data.sections.map((s) => chip(s, s))}</div>
      <div className="space-y-2" data-testid="faq-list">
        {items.map((it) => <Item key={it.id} it={it} />)}
        {!items.length && data.items.length > 0 && <p className="text-sm text-neutral-500" data-testid="faq-empty">Ничего не найдено. Нажмите «Спросить ИИ» — помощник ответит на ваш вопрос.</p>}
      </div>
    </div>
  );
}
