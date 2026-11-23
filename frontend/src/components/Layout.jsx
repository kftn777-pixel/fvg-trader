import { NavLink, Outlet } from "react-router-dom";
import { Suspense, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Activity, BookOpen, BarChart3, Upload, Settings as Cog, Code2, Brain, Radar, OctagonPause, Play, Bot, HelpCircle, Shield, Trophy, Layers, Compass, ScrollText, Sparkles, Library, FlaskConical } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg } from "@/lib/api";
import { useAuth } from "@/context/AuthContext";
import { AssistantWidget } from "@/components/assistant/AssistantWidget";
import { UserMenu, SubBanner } from "@/components/auth/UserMenu";
import { GuestBar, GuestLoginButton, AuthDialog } from "@/components/auth/Guest";
import { ServerStats } from "@/components/ServerStats";

const NAV = [
  { to: "/", label: "Терминал", icon: Activity, id: "nav-dashboard" },
  { to: "/showcase", label: "Результаты", icon: Trophy, id: "nav-showcase" },
  { to: "/about", label: "Описание", icon: ScrollText, id: "nav-about" },
  { to: "/journal", label: "Журнал", icon: BookOpen, id: "nav-journal" },
  { to: "/stats", label: "Статистика", icon: BarChart3, id: "nav-stats" },
  { to: "/presets", label: "Наборы", icon: Layers, id: "nav-presets" },
  { to: "/breakouts", label: "Пробои", icon: Radar, id: "nav-breakouts" },
  { to: "/autotrade", label: "Автоторговля", icon: Bot, id: "nav-autotrade" },
  { to: "/advisor", label: "Советник", icon: Compass, id: "nav-advisor" },
  { to: "/forecast", label: "Прогноз", icon: Sparkles, id: "nav-forecast" },
  { to: "/memory", label: "Память", icon: Library, id: "nav-memory" },
  { to: "/self", label: "Самоанализ", icon: Brain, id: "nav-self" },
  { to: "/tester", label: "Тестер", icon: FlaskConical, id: "nav-tester" },
  { to: "/import", label: "Импорт CSV", icon: Upload, id: "nav-import" },
  { to: "/pine", label: "Pine Script", icon: Code2, id: "nav-pine", admin: true },
  { to: "/settings", label: "Настройки", icon: Cog, id: "nav-settings" },
  { to: "/help", label: "Помощь", icon: HelpCircle, id: "nav-help" },
];

const PauseButton = () => {
  const [paused, setPaused] = useState(null);
  useEffect(() => { api.get("/settings").then((r) => setPaused(r.data.paused)); }, []);
  const toggle = async () => {
    try {
      const r = await api.post("/settings/pause", null, { params: { paused: !paused } });
      setPaused(r.data.paused);
      window.dispatchEvent(new Event("fvg:refresh"));
      toast(r.data.paused ? "Аварийная пауза включена" : "Торговля возобновлена");
    } catch (e) { toast.error(errMsg(e)); }
  };
  if (paused === null) return null;
  return (
    <button data-testid="emergency-pause-toggle" onClick={toggle} title={paused ? "Снять аварийную паузу" : "Аварийная пауза — заблокировать новые входы"}
      className={`flex items-center gap-2 px-2.5 py-1.5 text-xs font-mono uppercase tracking-wider whitespace-nowrap border rounded-sm transition-colors duration-200 ${paused ? "bg-red-600 border-red-500 text-white hover:bg-red-500" : "border-neutral-700 text-neutral-300 hover:border-red-500 hover:text-red-400"}`}>
      {paused ? <Play className="w-3.5 h-3.5" /> : <OctagonPause className="w-3.5 h-3.5" />}
      <span className="hidden lg:inline">{paused ? "Пауза · снять" : "Аварийная пауза"}</span>
    </button>
  );
};

const useLabelsFit = (ref, n) => {
  const [fit, setFit] = useState(true);
  const full = useRef(0);
  useLayoutEffect(() => {
    const el = ref.current;
    const check = () => {
      if (fit) full.current = el.scrollWidth;
      setFit(el.clientWidth >= full.current);
    };
    check();
    const ro = new ResizeObserver(check);
    ro.observe(el);
    ro.observe(el.firstChild);
    return () => ro.disconnect();
  }, [ref, fit, n]);
  return fit;
};

export const Layout = () => {
  const { user } = useAuth();
  const isAdmin = user?.role === "admin";
  const nav = [...NAV.filter((n) => !n.admin || isAdmin), ...(isAdmin ? [{ to: "/admin", label: "Админ", icon: Shield, id: "nav-admin" }] : [])];
  const navRef = useRef(null);
  const fit = useLabelsFit(navRef, nav.length);
  return (
  <div className="relative z-10 min-h-screen">
    <header className="sticky top-0 z-40 bg-[#0a0a0a] border-b border-[#262626]">
      <div className="flex items-center gap-4 px-4 sm:px-6 h-14">
        <div className="flex items-center gap-2 shrink-0" data-testid="app-logo">
          <div className="w-6 h-6 grid grid-cols-2 gap-[2px]">
            <span className="bg-[#eab308]" /><span className="bg-[#f97316]" /><span className="bg-[#3b82f6]" /><span className="bg-[#a855f7]" />
          </div>
          <span className="hidden sm:inline font-display font-black tracking-tight text-lg">FVG<span className="text-neutral-500">/</span>TRADER</span>
          <span className="hidden min-[2000px]:inline font-mono text-[10px] text-neutral-500 border border-neutral-800 px-1">v1.1</span>
        </div>
        <nav ref={navRef} data-testid="main-nav" className="flex-1 min-w-0 overflow-x-auto scroll-thin">
          <div className="flex items-center gap-0.5 w-max">
          {nav.map(({ to, label, icon: Icon, id }) => (
            <NavLink key={to} to={to} end data-testid={id} title={label}
              className={({ isActive }) => `flex items-center gap-1.5 ${fit ? "px-2" : "px-2.5"} h-14 text-[12px] border-b-2 whitespace-nowrap shrink-0 transition-colors duration-200 ${isActive ? "border-[#3b82f6] text-white" : "border-transparent text-neutral-400 hover:text-white"}`}>
              <Icon className="w-4 h-4" />{fit && <span>{label}</span>}
            </NavLink>
          ))}
          </div>
        </nav>
      </div>
      <SubBanner />
      <GuestBar />
    </header>
    <div data-testid="header-tools-row" className="relative z-30 flex items-center justify-end gap-2 sm:gap-3 px-4 sm:px-6 py-1.5 border-b border-[#1a1a1a] bg-[#0a0a0a]">
      <ServerStats /><PauseButton /><UserMenu /><GuestLoginButton />
    </div>
    <main className="px-4 sm:px-6 py-6 pb-28 max-w-[1680px] mx-auto">
      <Suspense fallback={<div className="font-mono text-xs text-neutral-500 animate-pulse" data-testid="page-loading">загрузка…</div>}>
        <Outlet />
      </Suspense>
    </main>
    <AssistantWidget />
    <AuthDialog />
  </div>
  );
};
