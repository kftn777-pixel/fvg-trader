import { useEffect, useState } from "react";
import { Database, HardDrive, MemoryStick, Cpu } from "lucide-react";
import { api } from "@/lib/api";

const size = (b) => (b >= 1e9 ? `${(b / 1e9).toFixed(2)} ГБ` : `${(b / 1e6).toFixed(b >= 1e8 ? 0 : 1)} МБ`);
const freeTone = (v) => (v == null ? "text-neutral-500" : v < 10 ? "text-red-400" : v < 25 ? "text-amber-300" : "text-emerald-400");
const loadTone = (v) => (v == null ? "text-neutral-500" : v > 85 ? "text-red-400" : v > 60 ? "text-amber-300" : "text-emerald-400");
const pct = (v) => (v == null ? "—" : `${Math.round(v)}%`);

const Item = ({ icon: Icon, value, cls = "text-neutral-200", testId, wide }) => (
  <span data-testid={testId} className={`items-center gap-1 ${wide ? "hidden 2xl:flex" : "flex"}`}>
    <Icon className="w-3.5 h-3.5 text-neutral-500" /><span className={`tabular-nums ${cls}`}>{value}</span>
  </span>
);

export const ServerStats = () => {
  const [s, setS] = useState(null);
  useEffect(() => {
    let alive = true;
    const load = () => api.get("/server/stats").then((r) => alive && setS(r.data)).catch(() => {});
    load();
    const id = setInterval(load, 10000);
    return () => { alive = false; clearInterval(id); };
  }, []);
  if (!s) return null;
  const tip = `Сервер · обновление каждые 10 с\nБаза данных: ${size(s.db_bytes)} на диске (данные ${size(s.db_data_bytes)}, записей ${s.db_objects.toLocaleString("ru-RU")})\n`
    + `Свободно диска: ${pct(s.disk_free_pct)} из ${size(s.disk_total)}\nСвободно памяти: ${pct(s.mem_free_pct)} из ${size(s.mem_total)}\nЗагрузка процессора: ${pct(s.cpu_pct)} (ядер ${s.cores})`;
  return (
    <div data-testid="server-stats" title={tip} className="flex items-center gap-2 sm:gap-3 h-8 px-2 sm:px-2.5 border border-[#262626] rounded-sm font-mono text-[11px] cursor-default">
      <Item icon={Database} value={size(s.db_bytes)} testId="server-stats-db" wide />
      <Item icon={HardDrive} value={pct(s.disk_free_pct)} cls={freeTone(s.disk_free_pct)} testId="server-stats-disk" wide />
      <Item icon={MemoryStick} value={pct(s.mem_free_pct)} cls={freeTone(s.mem_free_pct)} testId="server-stats-mem" />
      <Item icon={Cpu} value={pct(s.cpu_pct)} cls={loadTone(s.cpu_pct)} testId="server-stats-cpu" />
    </div>
  );
};
