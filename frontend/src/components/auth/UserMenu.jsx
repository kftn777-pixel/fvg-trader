import { Link, NavLink } from "react-router-dom";
import { LogOut, CreditCard, Shield, User } from "lucide-react";
import { useAuth } from "@/context/AuthContext";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";

const day = (s) => (s ? new Date(s).toLocaleDateString("ru-RU", { day: "2-digit", month: "2-digit", year: "2-digit" }) : "—");
const left = (s) => (s ? Math.ceil((new Date(s) - Date.now()) / 86400000) : 0);

export const subLabel = (u) => {
  if (u.role === "admin") return { text: "админ", tone: "text-[#a855f7] border-[#a855f7]/40" };
  if (u.blocked) return { text: "заблокирован", tone: "text-red-400 border-red-500/40" };
  if (!u.active) return { text: "подписка истекла", tone: "text-red-400 border-red-500/40" };
  const trial = !u.paid_until;
  return { text: `${trial ? "пробный" : "активна"} · до ${day(u.until)}`, tone: trial ? "text-amber-300 border-amber-500/40" : "text-emerald-300 border-emerald-500/40" };
};

export const SubBanner = () => {
  const { user } = useAuth();
  if (!user || user.role === "admin") return null;
  const d = left(user.until);
  if (user.active && d > 2) return null;
  return (
    <div data-testid="sub-banner" className={`px-6 py-2 text-sm flex items-center gap-4 border-b ${user.active ? "bg-amber-500/10 border-amber-500/30 text-amber-200" : "bg-red-600/15 border-red-500/40 text-red-200"}`}>
      <span>{user.active ? `Доступ заканчивается через ${d} дн. (${day(user.until)}).` : "Подписка закончилась: движок, сигналы и автоторговля остановлены. Данные сохранены — только просмотр."}</span>
      <Link to="/billing" data-testid="sub-banner-pay" className="ml-auto px-3 py-1 bg-[#eab308] text-black text-xs font-medium hover:bg-[#facc15] transition-colors duration-200">Продлить доступ</Link>
    </div>
  );
};

export const UserMenu = () => {
  const { user, logout } = useAuth();
  if (!user) return null;
  const l = subLabel(user);
  return (
    <DropdownMenu>
      <DropdownMenuTrigger data-testid="user-menu-trigger" className="flex items-center gap-2 h-8 pl-1 pr-3 border border-neutral-800 hover:border-neutral-600 rounded-sm transition-colors duration-200 outline-none">
        {user.picture ? <img src={user.picture} alt="" className="w-6 h-6 rounded-sm" /> : <span className="w-6 h-6 bg-neutral-800 flex items-center justify-center"><User className="w-3.5 h-3.5" /></span>}
        <span className={`hidden sm:inline font-mono text-[10px] uppercase tracking-wider border px-1.5 py-0.5 whitespace-nowrap ${l.tone}`} data-testid="user-sub-badge">{l.text}</span>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-60 bg-[#111] border-[#262626]">
        <DropdownMenuLabel className="font-normal">
          <div className="text-sm truncate" data-testid="user-menu-name">{user.name}</div>
          <div className="text-xs text-neutral-500 truncate" data-testid="user-menu-email">{user.email}</div>
        </DropdownMenuLabel>
        <DropdownMenuSeparator className="bg-[#262626]" />
        <DropdownMenuItem asChild><NavLink to="/billing" data-testid="user-menu-billing" className="cursor-pointer"><CreditCard className="w-4 h-4 mr-2" />Подписка</NavLink></DropdownMenuItem>
        {user.role === "admin" && <DropdownMenuItem asChild><NavLink to="/admin" data-testid="user-menu-admin" className="cursor-pointer"><Shield className="w-4 h-4 mr-2" />Админ-панель</NavLink></DropdownMenuItem>}
        <DropdownMenuSeparator className="bg-[#262626]" />
        <DropdownMenuItem data-testid="user-menu-logout" onClick={logout} className="cursor-pointer text-red-400"><LogOut className="w-4 h-4 mr-2" />Выйти</DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
};
