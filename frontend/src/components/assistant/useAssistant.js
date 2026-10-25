import { useCallback, useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { api, BACKEND_URL, errMsg } from "@/lib/api";

const KEY = "fvg:assistant:sid";

const parseEvents = (buf) => {
  const parts = buf.split("\n\n");
  const rest = parts.pop();
  const events = parts.map((p) => {
    let ev = "message"; let data = "";
    p.split("\n").forEach((l) => {
      if (l.startsWith("event:")) ev = l.slice(6).trim();
      else if (l.startsWith("data:")) data += l.slice(5).trim();
    });
    return { ev, data: data ? JSON.parse(data) : {} };
  });
  return { events, rest };
};

export const useAssistant = () => {
  const [sid, setSid] = useState(() => localStorage.getItem(KEY));
  const [messages, setMessages] = useState([]);
  const [sessions, setSessions] = useState([]);
  const [busy, setBusy] = useState(false);
  const abortRef = useRef(null);
  const sidRef = useRef(sid);
  useEffect(() => { sidRef.current = sid; }, [sid]);

  const loadSessions = useCallback(() => api.get("/assistant/sessions").then((r) => setSessions(r.data)).catch(() => {}), []);

  const open = useCallback(async (id) => {
    setSid(id);
    if (id) localStorage.setItem(KEY, id); else localStorage.removeItem(KEY);
    if (!id) { setMessages([]); return; }
    try { setMessages((await api.get(`/assistant/sessions/${id}`)).data); } catch { setMessages([]); }
  }, []);

  useEffect(() => { if (sid) open(sid); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const remove = useCallback(async (id) => {
    await api.delete(`/assistant/sessions/${id}`);
    if (id === sid) open(null);
    loadSessions();
  }, [sid, open, loadSessions]);

  const append = (t) => setMessages((m) => {
    const last = m[m.length - 1];
    return [...m.slice(0, -1), { ...last, text: last.text + t }];
  });

  const send = useCallback(async (text, fresh = false) => {
    const q = text.trim();
    if (!q) return;
    if (busy) { toast("Подождите, помощник ещё отвечает на предыдущий вопрос"); return; }
    setBusy(true);
    if (fresh) { setSid(null); sidRef.current = null; localStorage.removeItem(KEY); }
    const pair = [{ role: "user", text: q }, { role: "assistant", text: "", pending: true }];
    setMessages((m) => (fresh ? pair : [...m, ...pair]));
    const ctrl = new AbortController(); abortRef.current = ctrl;
    try {
      const res = await fetch(`${BACKEND_URL}/api/assistant/chat`, {
        method: "POST", headers: { "Content-Type": "application/json" }, signal: ctrl.signal, credentials: "include",
        body: JSON.stringify({ text: q, session_id: sidRef.current, page: window.location.pathname }),
      });
      if (res.status === 401) window.dispatchEvent(new Event("fvg:need-login"));
      if (!res.ok) throw new Error(res.status === 401 ? "Войдите или зарегистрируйтесь, чтобы задать вопрос помощнику" : res.status === 402 ? "Подписка закончилась — помощник недоступен до продления" : `Ошибка ${res.status}`);
      const reader = res.body.getReader(); const dec = new TextDecoder(); let buf = "";
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        const { events, rest } = parseEvents(buf + dec.decode(value, { stream: true })); buf = rest;
        events.forEach(({ ev, data }) => {
          if (ev === "session") { setSid(data.session_id); localStorage.setItem(KEY, data.session_id); }
          else if (ev === "error") append(`\n\n⚠ ${data.error}`);
          else if (data.t) append(data.t);
        });
      }
    } catch (e) {
      if (e.name !== "AbortError") append(`\n\n⚠ ${errMsg(e)}`);
    } finally {
      setMessages((m) => m.map((x) => (x.pending ? { ...x, pending: false } : x)));
      setBusy(false); abortRef.current = null; loadSessions();
    }
  }, [busy, loadSessions]);

  const stop = () => abortRef.current?.abort();

  return { sid, messages, sessions, busy, send, stop, open, remove, loadSessions };
};
