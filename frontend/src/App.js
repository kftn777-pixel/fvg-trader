import { useEffect } from "react";
import "@/App.css";
import { BrowserRouter, Routes, Route } from "react-router-dom";
import { Toaster } from "@/components/ui/sonner";
import { Layout } from "@/components/Layout";
import Dashboard from "@/pages/Dashboard";
import Journal from "@/pages/Journal";
import Statistics from "@/pages/Statistics";
import ImportCsv from "@/pages/ImportCsv";
import Settings from "@/pages/Settings";
import PineScript from "@/pages/PineScript";
import SelfAnalysis from "@/pages/SelfAnalysis";
import Breakouts from "@/pages/Breakouts";
import Autotrade from "@/pages/Autotrade";
import Help from "@/pages/Help";

function App() {
  useEffect(() => { document.documentElement.classList.add("dark"); }, []);
  return (
    <div className="App grain">
      <BrowserRouter>
        <Routes>
          <Route element={<Layout />}>
            <Route path="/" element={<Dashboard />} />
            <Route path="/journal" element={<Journal />} />
            <Route path="/stats" element={<Statistics />} />
            <Route path="/breakouts" element={<Breakouts />} />
            <Route path="/autotrade" element={<Autotrade />} />
            <Route path="/self" element={<SelfAnalysis />} />
            <Route path="/import" element={<ImportCsv />} />
            <Route path="/settings" element={<Settings />} />
            <Route path="/pine" element={<PineScript />} />
            <Route path="/help" element={<Help />} />
          </Route>
        </Routes>
      </BrowserRouter>
      <Toaster theme="dark" position="bottom-left" />
    </div>
  );
}

export default App;
