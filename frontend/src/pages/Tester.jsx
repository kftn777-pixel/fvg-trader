import { useState } from "react";
import { FlaskConical, Radio } from "lucide-react";
import { Lab } from "@/components/tester/Lab";
import { TestnetPanel } from "@/components/tester/TestnetPanel";

const TABS = [["lab", "Стратегии", FlaskConical], ["testnet", "Bybit Testnet", Radio]];

export default function Tester() {
  const [tab, setTab] = useState("lab");
  return (
    <div className="space-y-6" data-testid="tester-page">
      <div className="flex items-end justify-between flex-wrap gap-4">
        <div>
          <h1 className="font-display font-bold tracking-tight text-3xl sm:text-4xl lg:text-5xl">Тестер стратегий</h1>
          <p className="text-neutral-500 text-sm mt-2 max-w-3xl">Опишите стратегию словами — ИИ соберёт её из готовых блоков, тестер прогонит по истории до 5 лет, нарисует сделки и
            покажет сильные и слабые стороны. Удачные сделки можно добавить в общую историю, а сигналы — отправлять на Bybit testnet.</p>
        </div>
        <div className="flex border border-[#262626]" data-testid="tester-tabs">
          {TABS.map(([k, l, Icon]) => (
            <button key={k} data-testid={`tester-tab-${k}`} onClick={() => setTab(k)}
              className={`px-4 h-9 text-sm flex items-center gap-2 transition-colors duration-150 ${tab === k ? "bg-[#3b82f6] text-white" : "text-neutral-400 hover:text-white"}`}>
              <Icon className="w-4 h-4" />{l}</button>))}
        </div>
      </div>
      {tab === "lab" ? <Lab /> : <TestnetPanel />}
    </div>
  );
}
