import { useState } from "react";
import { Link, Navigate } from "react-router-dom";
import { toast } from "sonner";
import { api, errMsg } from "@/lib/api";
import { useAuth } from "@/context/AuthContext";

const google = () => {
  // REMINDER: DO NOT HARDCODE THE URL, OR ADD ANY FALLBACKS OR REDIRECT URLS, THIS BREAKS THE AUTH
  const redirectUrl = window.location.origin + "/";
  window.location.href = `https://auth.emergentagent.com/?redirect=${encodeURIComponent(redirectUrl)}`;
};

const Field = ({ label, ...p }) => (
  <label className="block">
    <span className="text-xs text-neutral-400">{label}</span>
    <input {...p} className="mt-1.5 w-full h-11 bg-[#0a0a0a] border border-[#262626] focus:border-[#3b82f6] outline-none px-3 text-sm font-mono transition-colors duration-200" />
  </label>
);

const Logo = () => (
  <div className="flex items-center gap-2">
    <div className="w-7 h-7 grid grid-cols-2 gap-[2px]"><span className="bg-[#eab308]" /><span className="bg-[#f97316]" /><span className="bg-[#3b82f6]" /><span className="bg-[#a855f7]" /></div>
    <span className="font-display font-black tracking-tight text-xl">FVG<span className="text-neutral-500">/</span>TRADER</span>
  </div>
);

const Pitch = () => (
  <div className="hidden lg:flex flex-col justify-between p-12 border-r border-[#262626] bg-[#0d0d0d]">
    <Logo />
    <div className="space-y-6 max-w-md">
      <h1 className="font-display font-black text-4xl sm:text-5xl lg:text-6xl leading-[1.05] tracking-tight">Свой торговый<br />кабинет.</h1>
      <p className="text-neutral-400 leading-relaxed">Движок FVG + фракталы Вильямса на W/D/H4, бэктест, пробои, сигналы в ваш Telegram и автоторговля через MT5 или Bybit. Настройки, сделки и ключи — только ваши.</p>
      <div className="flex gap-2 font-mono text-[11px] text-neutral-500">
        {["W FVG", "D FVG", "H4 FVG", "Фракталы"].map((t, i) => <span key={t} className="px-2 py-1 border border-[#262626]" style={{ color: ["#eab308", "#f97316", "#3b82f6", "#a855f7"][i] }}>{t}</span>)}
      </div>
    </div>
    <div className="font-mono text-[11px] text-neutral-600">7 дней бесплатно · затем помесячная подписка</div>
  </div>
);

export const AuthForm = ({ onDone, initial = "login" }) => {
  const { setUser } = useAuth();
  const [mode, setMode] = useState(initial);
  const [form, setForm] = useState({ email: "", password: "", name: "" });
  const [busy, setBusy] = useState(false);
  const f = (k) => ({ value: form[k], onChange: (e) => setForm({ ...form, [k]: e.target.value }) });
  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    try { const r = await api.post(`/auth/${mode}`, { ...form, ref: localStorage.getItem("fvg:ref") || "" }); setUser(r.data); onDone?.(r.data); } catch (err) { toast.error(errMsg(err)); } finally { setBusy(false); }
  };
  const tab = (m, label) => (
    <button type="button" data-testid={`auth-tab-${m}`} onClick={() => setMode(m)}
      className={`flex-1 h-10 text-sm border-b-2 transition-colors duration-200 ${mode === m ? "border-[#3b82f6] text-white" : "border-transparent text-neutral-500 hover:text-white"}`}>{label}</button>
  );
  return (
        <form onSubmit={submit} className="w-full max-w-sm space-y-5 fade-up" data-testid="auth-form">
          <div className="flex">{tab("login", "Вход")}{tab("register", "Регистрация")}</div>
          {mode === "register" && <Field label="Имя" data-testid="auth-name-input" {...f("name")} />}
          <Field label="Email" type="email" required data-testid="auth-email-input" autoComplete="email" {...f("email")} />
          <Field label="Пароль" type="password" required minLength={6} data-testid="auth-password-input" autoComplete={mode === "login" ? "current-password" : "new-password"} {...f("password")} />
          <button type="submit" disabled={busy} data-testid="auth-submit-button"
            className="w-full h-11 bg-[#3b82f6] hover:bg-[#2563eb] disabled:opacity-50 text-white text-sm font-medium transition-colors duration-200">
            {busy ? "…" : mode === "login" ? "Войти" : "Создать кабинет · 7 дней бесплатно"}
          </button>
          <div className="flex items-center gap-3 text-[11px] text-neutral-600 font-mono"><span className="flex-1 h-px bg-[#262626]" />или<span className="flex-1 h-px bg-[#262626]" /></div>
          <button type="button" onClick={google} data-testid="auth-google-button"
            className="w-full h-11 border border-[#262626] hover:border-neutral-500 text-sm flex items-center justify-center gap-3 transition-colors duration-200">
            <svg viewBox="0 0 48 48" className="w-4 h-4"><path fill="#FFC107" d="M43.6 20.5H42V20H24v8h11.3C33.7 32.7 29.2 36 24 36c-6.6 0-12-5.4-12-12s5.4-12 12-12c3.1 0 5.8 1.2 7.9 3.1l5.7-5.7C34 6.1 29.3 4 24 4 12.9 4 4 12.9 4 24s8.9 20 20 20 20-8.9 20-20c0-1.3-.1-2.4-.4-3.5z" /><path fill="#FF3D00" d="m6.3 14.7 6.6 4.8C14.7 15.1 19 12 24 12c3.1 0 5.8 1.2 7.9 3.1l5.7-5.7C34 6.1 29.3 4 24 4 16.3 4 9.7 8.3 6.3 14.7z" /><path fill="#4CAF50" d="M24 44c5.2 0 9.9-2 13.4-5.2l-6.2-5.2C29.2 35.1 26.7 36 24 36c-5.2 0-9.6-3.3-11.3-8l-6.5 5C9.5 39.6 16.2 44 24 44z" /><path fill="#1976D2" d="M43.6 20.5H42V20H24v8h11.3c-.8 2.2-2.2 4.2-4.1 5.6l6.2 5.2C37 39.2 44 34 44 24c0-1.3-.1-2.4-.4-3.5z" /></svg>
            Войти через Google
          </button>
          <p className="text-[11px] text-neutral-600 leading-relaxed">Регистрируясь, вы получаете отдельный кабинет: свои настройки, движок, сделки, ключи бирж и Telegram-бот.</p>
        </form>
  );
};

export default function Login() {
  const { user } = useAuth();
  if (user) return <Navigate to="/" replace />;
  return (
    <div className="min-h-screen grid lg:grid-cols-2 relative z-10" data-testid="login-page">
      <Pitch />
      <div className="flex flex-col items-center justify-center p-6 gap-6">
        <div className="lg:hidden"><Logo /></div>
        <AuthForm />
        <Link to="/" data-testid="login-guest-link" className="text-xs text-neutral-500 hover:text-white underline">Посмотреть платформу без входа</Link>
      </div>
    </div>
  );
}
