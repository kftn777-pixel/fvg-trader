import { useEffect, useRef, useState } from "react";
import { FileText, Send, Copy, EyeOff, Eye, Trash2, Settings2, BellPlus } from "lucide-react";
import { toast } from "sonner";
import { api, errMsg, fmtPrice, STRATEGY_NAMES, stratLabel } from "@/lib/api";

const Item = ({ icon: Icon, label, hint, onClick, danger, testId }) => (
  <button data-testid={testId} onClick={onClick}
    className={`w-full flex items-center gap-3 px-3 h-8 text-[13px] text-left hover:bg-[#F0F3FA] transition-colors ${danger ? "text-[#F23645]" : "text-[#131722]"}`}>
    <Icon className="w-4 h-4 text-[#434651]" /><span className="flex-1">{label}</span>{hint && <span className="text-[11px] text-[#787B86]">{hint}</span>}
  </button>
);
const Sep = () => <div className="my-1 border-t border-[#E0E3EB]" />;

export const TradeMenu = ({ menu, onClose, onOpenTrade, onHide, onShowAll, hiddenCount, onDeleted, onSettings }) => {
  const ref = useRef(null);
  useEffect(() => {
    const h = (e) => { if (ref.current && !ref.current.contains(e.target)) onClose(); };
    const k = (e) => e.key === "Escape" && onClose();
    window.addEventListener("mousedown", h);
    window.addEventListener("keydown", k);
    return () => { window.removeEventListener("mousedown", h); window.removeEventListener("keydown", k); };
  }, [onClose]);
  const tr = menu.tr;
  const run = (fn) => async () => { onClose(); try { await fn(); } catch (e) { toast.error(errMsg(e)); } };
  const title = `${tr.direction === "long" ? "Длинная" : "Короткая"} позиция · ${stratLabel(tr.strategy)}`;
  return (
    <div ref={ref} data-testid="trade-context-menu" className="absolute z-30 w-72 bg-white border border-[#E0E3EB] rounded-md shadow-xl py-1 fade-up"
      style={{ left: menu.x, top: menu.y }} onContextMenu={(e) => e.preventDefault()}>
      <div className="px-3 py-1.5 text-[11px] text-[#787B86] truncate">{title}</div>
      <Item testId="menu-open-trade" icon={FileText} label="Открыть карточку сделки" onClick={run(() => onOpenTrade?.(tr.id))} />
      <Item testId="menu-send-telegram" icon={Send} label="Отправить график в Telegram" onClick={run(async () => {
        const r = await api.post(`/trades/${tr.id}/resend`);
        toast(`Графики: ${r.data.charts_status}`);
      })} />
      <Item testId="menu-alert" icon={BellPlus} label="Напомнить в Telegram об уровнях" onClick={run(async () => {
        await api.post(`/trades/${tr.id}/notify-levels`);
        toast.success("Уровни отправлены в Telegram");
      })} />
      <Sep />
      <Item testId="menu-copy" icon={Copy} label="Копировать уровни" hint="Ctrl + C" onClick={run(async () => {
        const s = menu.symbol;
        await navigator.clipboard.writeText(`${s} ${STRATEGY_NAMES[tr.strategy] || tr.strategy} ${tr.direction.toUpperCase()} вход ${fmtPrice(tr.entry, s)} стоп ${fmtPrice(tr.sl, s)} тейк ${fmtPrice(tr.tp, s)}`);
        toast.success("Скопировано");
      })} />
      <Sep />
      <Item testId="menu-hide" icon={EyeOff} label="Скрыть" onClick={run(() => onHide(tr.id))} />
      {hiddenCount > 0 && <Item testId="menu-show-all" icon={Eye} label={`Показать скрытые (${hiddenCount})`} onClick={run(onShowAll)} />}
      <Item testId="menu-delete" icon={Trash2} label="Удалить из журнала" hint="Del" danger onClick={run(async () => {
        if (!window.confirm("Удалить сделку из журнала? Статистика пересчитается.")) return;
        await api.delete(`/trades/${tr.id}`);
        toast("Сделка удалена");
        onDeleted?.();
      })} />
      <Sep />
      <Item testId="menu-settings" icon={Settings2} label="Настройки…" onClick={run(onSettings)} />
    </div>
  );
};

export const PositionSettings = ({ open, onClose, value, onChange }) => {
  const [v, setV] = useState(value);
  useEffect(() => setV(value), [value, open]);
  if (!open) return null;
  return (
    <div data-testid="position-settings" className="absolute z-30 right-24 top-14 w-72 bg-white border border-[#E0E3EB] rounded-md shadow-xl p-4 text-[#131722] fade-up">
      <div className="text-sm font-semibold mb-3">Настройки позиций</div>
      <label className="block text-xs text-[#787B86] mb-1">Размер счёта (для «Количество» и ПР/УБ)</label>
      <input data-testid="position-account-input" type="number" value={v.account} onChange={(e) => setV({ ...v, account: Number(e.target.value) })}
        className="w-full h-8 border border-[#D1D4DC] px-2 text-sm mb-3 outline-none focus:border-[#2962FF]" />
      <label className="flex items-center gap-2 text-sm mb-4">
        <input data-testid="position-labels-checkbox" type="checkbox" checked={v.labels} onChange={(e) => setV({ ...v, labels: e.target.checked })} />
        Показывать подписи Стоп / Цель / ПР/УБ
      </label>
      <div className="flex justify-end gap-2">
        <button data-testid="position-settings-cancel" onClick={onClose} className="h-8 px-3 text-sm border border-[#D1D4DC] rounded">Отмена</button>
        <button data-testid="position-settings-save" onClick={() => { onChange(v); onClose(); }} className="h-8 px-3 text-sm bg-[#131722] text-white rounded">Ок</button>
      </div>
    </div>
  );
};
