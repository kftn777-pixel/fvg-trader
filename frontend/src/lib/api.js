import axios from "axios";

export const BACKEND_URL = process.env.REACT_APP_BACKEND_URL;
export const api = axios.create({ baseURL: `${BACKEND_URL}/api`, withCredentials: true });

let refreshing = null;
api.interceptors.response.use((r) => r, async (e) => {
  const cfg = e.config || {};
  const url = cfg.url || "";
  if (e.response?.status === 401 && !cfg._retry && !url.startsWith("/auth/")) {
    cfg._retry = true;
    refreshing = refreshing || api.post("/auth/refresh").finally(() => { refreshing = null; });
    try { await refreshing; return api(cfg); } catch {
      window.dispatchEvent(new Event("fvg:logout"));
      if ((cfg.method || "get").toLowerCase() !== "get" || String(e.response?.data?.detail || "").startsWith("Войдите")) window.dispatchEvent(new Event("fvg:need-login"));
    }
  }
  if (e.response?.status === 402) window.dispatchEvent(new Event("fvg:expired"));
  return Promise.reject(e);
});

const fmtDetail = (d) => (Array.isArray(d)
  ? d.map((x) => (x?.msg ? `${(x.loc || []).filter((l) => l !== "body").join(".") || "поле"}: ${x.msg}` : JSON.stringify(x))).join("; ")
  : JSON.stringify(d));
export const errMsg = (e) => e?.response?.data?.detail
  ? (typeof e.response.data.detail === "string" ? e.response.data.detail : fmtDetail(e.response.data.detail))
  : e?.message || "Ошибка";

export const STRATEGIES = ["S1", "S2", "S3", "R-C", "R-A"];
export const STRATEGY_NAMES = {
  S1: "S1 Коррекция W→H4", S2: "S2 Тренд (этап 2)", S3: "S3 Тренд (этап 3)",
  "R-C": "R-C Боковик консерв.", "R-A": "R-A Боковик агрес.", MAN: "Ручная позиция",
};
export const stratLabel = (k) => STRATEGY_NAMES[k] || (k === "BO" ? "BO Пробой W" : k || "—");
export const PHASE_RU = { trend: "Тренд", correction: "Коррекция", range: "Боковик", undefined: "Не определена" };
export const STATUS_RU = {
  pending: "Лимит", open: "В позиции", closed: "Закрыта", cancelled: "Отменена",
  skipped_risk: "Пропущено по риску", skipped_vision: "Отсеяно фото-фильтром", paused: "Пауза", rejected_phase: "Фаза не определена", data_error: "Ошибка данных цены",
};
export const COLORS = { w: "#eab308", d: "#f97316", h4: "#3b82f6", frac: "#a855f7", cb: "#2563eb", bank: "#0891b2" };

export const fmtPrice = (p, sym = "") => p == null ? "—"
  : Number(p).toFixed(sym.endsWith("JPY") ? 3 : sym.startsWith("XAU") ? 2 : 5);
export const fmtR = (r) => r == null ? "—" : `${r > 0 ? "+" : ""}${Number(r).toFixed(2)}R`;
export const fmtDate = (s) => s ? new Date(s).toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", year: "2-digit", hour: "2-digit", minute: "2-digit" }) : "—";
