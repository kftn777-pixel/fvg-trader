import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { api } from "@/lib/api";

const Ctx = createContext(null);

export const AuthProvider = ({ children }) => {
  const [user, setUser] = useState(null);
  const [askLogin, setAskLogin] = useState(false);
  const check = useCallback(async () => {
    try { setUser((await api.get("/auth/me")).data); }
    catch {
      try { await api.post("/auth/refresh"); setUser((await api.get("/auth/me")).data); } catch { setUser(false); }
    }
  }, []);

  useEffect(() => {
    // returning from Google sign-in: AuthCallback exchanges session_id first
    if (window.location.hash?.includes("session_id=")) return;
    check();
  }, [check]);

  useEffect(() => {
    const out = () => setUser(false);
    const exp = () => check();
    const need = () => setAskLogin(true);
    window.addEventListener("fvg:logout", out);
    window.addEventListener("fvg:expired", exp);
    window.addEventListener("fvg:need-login", need);
    const t = setInterval(() => { api.post("/auth/refresh").catch(() => {}); }, 30 * 60 * 1000);
    return () => {
      window.removeEventListener("fvg:logout", out); window.removeEventListener("fvg:expired", exp);
      window.removeEventListener("fvg:need-login", need); clearInterval(t);
    };
  }, [check]);

  const logout = async () => { try { await api.post("/auth/logout"); } finally { window.location.href = "/"; } };
  return <Ctx.Provider value={{ user, setUser, check, logout, askLogin, setAskLogin }}>{children}</Ctx.Provider>;
};

export const useAuth = () => useContext(Ctx);
