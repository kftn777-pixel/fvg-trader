import { useState } from "react";
import { Save } from "lucide-react";

export const SaveBar = ({ onSave, busy }) => {
  const [name, setName] = useState("");
  const save = async () => {
    const auto = `Релиз от ${new Date().toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" }).replace(",", "")}`;
    if (await onSave(name.trim() || auto)) setName("");
  };
  return (
    <div className="flex flex-wrap items-center gap-2" data-testid="preset-save-bar">
      <input data-testid="preset-name-input" value={name} maxLength={60} onChange={(e) => setName(e.target.value)} onKeyDown={(e) => e.key === "Enter" && save()}
        placeholder="Название релиза, например «Широкий стоп + без красных»"
        className="h-10 w-full sm:w-[420px] bg-[#0a0a0a] border border-[#262626] px-3 text-sm focus:outline-none focus:border-[#3b82f6] transition-colors duration-150" />
      <button data-testid="preset-save-btn" onClick={save} disabled={busy}
        className="flex items-center gap-2 h-10 px-4 text-sm bg-[#3b82f6] hover:bg-blue-500 text-white rounded-sm transition-colors duration-150 disabled:opacity-50">
        <Save className="w-4 h-4" />Сохранить релиз
      </button>
    </div>
  );
};
