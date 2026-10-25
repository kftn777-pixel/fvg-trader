import { Eye, LogIn } from "lucide-react";
import { useAuth } from "@/context/AuthContext";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { AuthForm } from "@/pages/Login";

export const GuestBar = () => {
  const { user, setAskLogin } = useAuth();
  if (user !== false) return null;
  return (
    <div data-testid="guest-banner" className="px-4 sm:px-6 py-2 text-sm flex items-center gap-3 sm:gap-4 border-b bg-[#3b82f6]/10 border-[#3b82f6]/30 text-blue-100">
      <Eye className="w-4 h-4 shrink-0" />
      <span className="sm:hidden">Демо-режим: только просмотр.</span>
      <span className="hidden sm:inline">Вы смотрите демонстрационный кабинет: графики, сделки и настройки платформы. Чтобы что-то изменить и торговать — войдите или зарегистрируйтесь (7 дней бесплатно).</span>
      <button data-testid="guest-banner-login" onClick={() => setAskLogin(true)} className="ml-auto shrink-0 px-3 py-1 bg-[#3b82f6] text-white text-xs font-medium hover:bg-blue-500 transition-colors duration-200">Войти / Регистрация</button>
    </div>
  );
};

export const GuestLoginButton = () => {
  const { user, setAskLogin } = useAuth();
  if (user !== false) return null;
  return (
    <button data-testid="header-login-button" onClick={() => setAskLogin(true)} className="flex items-center gap-2 h-8 px-3 border border-[#3b82f6] text-sm whitespace-nowrap hover:bg-[#3b82f6] transition-colors duration-200">
      <LogIn className="w-4 h-4" />Войти
    </button>
  );
};

export const AuthDialog = () => {
  const { user, askLogin, setAskLogin } = useAuth();
  return (
    <Dialog open={askLogin && user === false} onOpenChange={setAskLogin}>
      <DialogContent className="bg-[#111] border-[#262626] max-w-md" data-testid="auth-dialog">
        <DialogHeader>
          <DialogTitle className="font-display">Нужен личный кабинет</DialogTitle>
          <DialogDescription>Чтобы вносить изменения, войдите или зарегистрируйтесь. У вас будут свои настройки, движок, сделки и Telegram-бот, 7 дней бесплатно.</DialogDescription>
        </DialogHeader>
        <AuthForm initial="register" onDone={() => { window.location.href = "/"; }} />
      </DialogContent>
    </Dialog>
  );
};
