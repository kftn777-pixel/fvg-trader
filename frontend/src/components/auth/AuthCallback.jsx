import { useEffect, useRef } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { api, errMsg } from "@/lib/api";
import { useAuth } from "@/context/AuthContext";

export const AuthCallback = () => {
  const done = useRef(false);
  const nav = useNavigate();
  const { setUser } = useAuth();
  useEffect(() => {
    if (done.current) return;
    done.current = true;
    const sid = new URLSearchParams(window.location.hash.slice(1)).get("session_id");
    window.history.replaceState(null, "", window.location.pathname);
    api.post("/auth/google", { session_id: sid, ref: localStorage.getItem("fvg:ref") || "" })
      .then((r) => { setUser(r.data); nav("/", { replace: true }); })
      .catch((e) => { toast.error(errMsg(e)); setUser(false); nav("/login", { replace: true }); });
  }, [nav, setUser]);
  return <div className="min-h-screen flex items-center justify-center font-mono text-xs text-neutral-500" data-testid="auth-callback">вход через Google…</div>;
};
