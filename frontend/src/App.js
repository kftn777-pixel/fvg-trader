import { lazy, Suspense, useEffect } from "react";
import "@/App.css";
import { BrowserRouter, Routes, Route, Navigate, useLocation } from "react-router-dom";
import { Toaster } from "@/components/ui/sonner";
import { Layout } from "@/components/Layout";
import { AuthProvider, useAuth } from "@/context/AuthContext";
import { AuthCallback } from "@/components/auth/AuthCallback";

const Dashboard = lazy(() => import("@/pages/Dashboard"));
const Journal = lazy(() => import("@/pages/Journal"));
const Statistics = lazy(() => import("@/pages/Statistics"));
const Presets = lazy(() => import("@/pages/Presets"));
const ImportCsv = lazy(() => import("@/pages/ImportCsv"));
const Settings = lazy(() => import("@/pages/Settings"));
const PineScript = lazy(() => import("@/pages/PineScript"));
const SelfAnalysis = lazy(() => import("@/pages/SelfAnalysis"));
const Breakouts = lazy(() => import("@/pages/Breakouts"));
const Autotrade = lazy(() => import("@/pages/Autotrade"));
const Help = lazy(() => import("@/pages/Help"));
const About = lazy(() => import("@/pages/About"));
const Login = lazy(() => import("@/pages/Login"));
const Billing = lazy(() => import("@/pages/Billing"));
const PaymentResult = lazy(() => import("@/pages/PaymentResult"));
const Admin = lazy(() => import("@/pages/Admin"));
const Showcase = lazy(() => import("@/pages/Showcase"));
const Advisor = lazy(() => import("@/pages/Advisor"));
const Forecast = lazy(() => import("@/pages/Forecast"));
const Memory = lazy(() => import("@/pages/Memory"));
const Tester = lazy(() => import("@/pages/Tester"));
const Loading = () => <div className="min-h-screen flex items-center justify-center font-mono text-xs text-neutral-500 animate-pulse" data-testid="auth-loading">загрузка…</div>;

const Protected = ({ children, admin, strict = admin }) => {
  const { user } = useAuth();
  if (user === null) return <Loading />;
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
    <Suspense fallback={<Loading />}>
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
        <Route path="/forecast" element={<Forecast />} />
        <Route path="/memory" element={<Memory />} />
        <Route path="/tester" element={<Tester />} />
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
    </Suspense>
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
