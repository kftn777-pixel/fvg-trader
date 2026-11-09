import { useEffect } from "react";
import "@/App.css";
import { BrowserRouter, Routes, Route, Navigate, useLocation } from "react-router-dom";
import { Toaster } from "@/components/ui/sonner";
import { Layout } from "@/components/Layout";
import { AuthProvider, useAuth } from "@/context/AuthContext";
import { AuthCallback } from "@/components/auth/AuthCallback";
import Dashboard from "@/pages/Dashboard";
import Journal from "@/pages/Journal";
import Statistics from "@/pages/Statistics";
import Presets from "@/pages/Presets";
import ImportCsv from "@/pages/ImportCsv";
import Settings from "@/pages/Settings";
import PineScript from "@/pages/PineScript";
import SelfAnalysis from "@/pages/SelfAnalysis";
import Breakouts from "@/pages/Breakouts";
import Autotrade from "@/pages/Autotrade";
import Help from "@/pages/Help";
import About from "@/pages/About";
import Login from "@/pages/Login";
import Billing from "@/pages/Billing";
import PaymentResult from "@/pages/PaymentResult";
import Admin from "@/pages/Admin";
import Showcase from "@/pages/Showcase";
import Advisor from "@/pages/Advisor";

const Protected = ({ children, admin, strict = admin }) => {
  const { user } = useAuth();
  if (user === null) return <div className="min-h-screen flex items-center justify-center font-mono text-xs text-neutral-500 animate-pulse" data-testid="auth-loading">загрузка…</div>;
  if (!user && strict) return <Navigate to="/login" replace />;
  if (admin && user.role !== "admin") return <Navigate to="/" replace />;
  return children;
};

function AppRouter() {
  const location = useLocation();
  useEffect(() => {
    const ref = new URLSearchParams(location.search).get("ref");
    if (ref) localStorage.setItem("fvg:ref", ref);
  }, [location.search]);
  if (location.hash?.includes("session_id=")) return <AuthCallback />;
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route element={<Protected><Layout /></Protected>}>
        <Route path="/" element={<Dashboard />} />
        <Route path="/journal" element={<Journal />} />
        <Route path="/stats" element={<Statistics />} />
        <Route path="/presets" element={<Presets />} />
        <Route path="/breakouts" element={<Breakouts />} />
        <Route path="/autotrade" element={<Autotrade />} />
        <Route path="/advisor" element={<Advisor />} />
        <Route path="/self" element={<SelfAnalysis />} />
        <Route path="/import" element={<ImportCsv />} />
        <Route path="/settings" element={<Settings />} />
        <Route path="/pine" element={<Protected admin><PineScript /></Protected>} />
        <Route path="/help" element={<Help />} />
        <Route path="/about" element={<About />} />
        <Route path="/showcase" element={<Showcase />} />
        <Route path="/billing" element={<Protected strict><Billing /></Protected>} />
        <Route path="/payment/:result" element={<PaymentResult />} />
        <Route path="/admin" element={<Protected admin><Admin /></Protected>} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}

function App() {
  useEffect(() => { document.documentElement.classList.add("dark"); }, []);
  return (
    <div className="App grain">
      <BrowserRouter>
        <AuthProvider>
          <AppRouter />
        </AuthProvider>
      </BrowserRouter>
      <Toaster theme="dark" position="bottom-left" />
    </div>
  );
}

export default App;
