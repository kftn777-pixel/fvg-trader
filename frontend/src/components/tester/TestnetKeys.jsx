import { useState } from "react";
import { Eye, EyeOff, KeyRound, Loader2, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg, fmtDate } from "@/lib/api";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";

const inp = "h-10 w-full bg-[#0a0a0a] border border-[#262626] px-3 text-sm font-mono outline-none focus:border-[#3b82f6]";
const SRC = { app: "введены в приложении", vault: "из защищённого хранилища", none: "не заданы" };

const KeysForm = ({ cfg, onChanged, onClose }) => {
  const [key, setKey] = useState("");
  const [secret, setSecret] = useState("");
  const [show, setShow] = useState(false);
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState(null);
  const run = async (fn, clearing) => {
    setBusy(true); setRes(null);
    try {
      const r = await fn();
      onChanged();
      if (clearing) { toast(cfg.from_env || r.data.config?.keys_source === "vault" ? "Ключи удалены — используются ключи из хранилища" : "Ключи удалены"); onClose(); return; }
      setRes(r.data.check);
      if (r.data.check?.ok) { toast(`Ключи работают · баланс ${r.data.check.equity?.toFixed(2)} USDT`); onClose(); }
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  const save = () => run(() => api.put("/testnet/keys", { key, secret }), false);
  const clear = () => run(() => api.delete("/testnet/keys"), true);
  return (
    <div className="space-y-3">
      <label className="block text-xs text-neutral-400">API Key
        <input data-testid="tn-keys-key" value={key} onChange={(e) => setKey(e.target.value)} autoComplete="off" className={`${inp} mt-1`} /></label>
      <label className="block text-xs text-neutral-400">API Secret
        <div className="relative mt-1">
          <input data-testid="tn-keys-secret" type={show ? "text" : "password"} value={secret} onChange={(e) => setSecret(e.target.value)} autoComplete="new-password" className={`${inp} pr-10`} />
          <button type="button" data-testid="tn-keys-show" onClick={() => setShow(!show)} className="absolute right-2 top-2.5 text-neutral-500 hover:text-white">{show ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}</button>
        </div></label>
      {res && !res.ok && <div data-testid="tn-keys-error" className="text-xs text-red-400 border-l-2 border-red-500/60 pl-2">Ключи сохранены, но проверка не прошла: {res.error}</div>}
      <div className="flex flex-wrap gap-2 pt-1">
        <button data-testid="tn-keys-save" disabled={busy || key.length < 8 || secret.length < 8} onClick={save}
          className="h-9 px-4 flex items-center gap-2 bg-[#3b82f6] text-white text-sm hover:bg-[#2563eb] disabled:opacity-40 transition-colors duration-150">
          {busy ? <Loader2 className="w-4 h-4 animate-spin" /> : <KeyRound className="w-4 h-4" />}Сохранить и проверить</button>
        {cfg.keys_source === "app" && <button data-testid="tn-keys-clear" disabled={busy} onClick={clear}
          className="h-9 px-3 flex items-center gap-2 border border-[#262626] text-sm text-neutral-300 hover:border-red-500/60 transition-colors duration-150"><Trash2 className="w-4 h-4" />Удалить ключи из приложения</button>}
      </div>
    </div>
  );
};

/** Bybit testnet API keys: current source + window to enter / replace them (keys change after re-creating the testnet API key). */
export const TestnetKeys = ({ cfg, onChanged }) => {
  const [open, setOpen] = useState(false);
  return (
    <div className="flex flex-wrap items-center gap-3 border border-[#262626] bg-[#0a0a0a] px-3 py-2.5" data-testid="tn-keys">
      <KeyRound className="w-4 h-4 text-neutral-500" />
      <div className="text-sm">API-ключи: <span data-testid="tn-keys-source" className={cfg.keys_source === "none" ? "text-red-400" : "text-emerald-400"}>{SRC[cfg.keys_source]}</span>
        {cfg.key && <span className="font-mono text-neutral-500 ml-2">{cfg.key}</span>}
        {cfg.keys_at && <span className="text-neutral-600 text-xs ml-2">· обновлены {fmtDate(cfg.keys_at)}</span>}</div>
      <button data-testid="tn-keys-open" onClick={() => setOpen(true)} className="ml-auto h-8 px-3 text-xs border border-[#3b82f6]/60 text-white hover:bg-[#3b82f6]/15 transition-colors duration-150">
        {cfg.keys_source === "none" ? "Ввести ключи" : "Заменить ключи"}</button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="bg-[#111111] border-[#262626] text-white max-w-md" data-testid="tn-keys-dialog">
          <DialogHeader>
            <DialogTitle>Ключи Bybit Testnet</DialogTitle>
            <DialogDescription className="text-neutral-400 text-xs">testnet.bybit.com → профиль → API → «Создать ключ» (системный, права: контракты — ордера и позиции). Новые ключи заменят текущие сразу и сразу проверяются.</DialogDescription>
          </DialogHeader>
          <KeysForm cfg={cfg} onChanged={onChanged} onClose={() => setOpen(false)} />
        </DialogContent>
      </Dialog>
    </div>
  );
};
