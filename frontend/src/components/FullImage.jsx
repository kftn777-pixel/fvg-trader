import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { ChevronLeft, ChevronRight, Download, X, ZoomIn, ZoomOut } from "lucide-react";

const b = "h-9 min-w-9 px-2 flex items-center justify-center gap-1 bg-[#111] border border-[#333] hover:border-neutral-400 text-white text-xs disabled:opacity-30";

export const FullImage = ({ src, title, onClose, onPrev, onNext, testId = "full-image" }) => {
  const [zoom, setZoom] = useState(false);
  useEffect(() => {
    const k = (e) => {
      if (e.key === "Escape") { e.stopPropagation(); e.preventDefault(); onClose(); }
      if (e.key === "ArrowLeft" && onPrev) { e.preventDefault(); onPrev(); }
      if (e.key === "ArrowRight" && onNext) { e.preventDefault(); onNext(); }
    };
    window.addEventListener("keydown", k, true);
    return () => window.removeEventListener("keydown", k, true);
  }, [onClose, onPrev, onNext]);
  const sep = src.includes("?") ? "&" : "?";
  return createPortal(
    <div data-testid={testId} className="fixed inset-0 z-[1000] bg-black flex flex-col pointer-events-auto" onClick={(e) => e.stopPropagation()}>
      <div className="flex items-center gap-2 px-4 h-12 border-b border-[#222] shrink-0">
        <button data-testid={`${testId}-prev`} disabled={!onPrev} onClick={onPrev} className={b} title="Предыдущая (←)"><ChevronLeft className="w-4 h-4" /></button>
        <button data-testid={`${testId}-next`} disabled={!onNext} onClick={onNext} className={b} title="Следующая (→)"><ChevronRight className="w-4 h-4" /></button>
        <span data-testid={`${testId}-title`} className="text-sm text-neutral-300 truncate ml-2">{title}</span>
        <div className="ml-auto flex gap-2 items-center">
          <a data-testid={`${testId}-download`} href={`${src}${sep}download=true`} download className={b} title="Скачать PNG"><Download className="w-4 h-4" />PNG</a>
          <button data-testid={`${testId}-zoom`} onClick={() => setZoom((z) => !z)} className={b} title={zoom ? "Вписать в экран" : "Увеличить 1:1"}>{zoom ? <ZoomOut className="w-4 h-4" /> : <ZoomIn className="w-4 h-4" />}</button>
          <button data-testid={`${testId}-close`} onClick={onClose} className={b} title="Закрыть (Esc)"><X className="w-4 h-4" /></button>
        </div>
      </div>
      <div className={`flex-1 min-h-0 ${zoom ? "overflow-auto" : "overflow-hidden flex items-center justify-center"} p-2`}>
        <img alt="chart" data-testid={`${testId}-img`} src={src} onClick={() => setZoom((z) => !z)}
          className={zoom ? "max-w-none cursor-zoom-out" : "max-w-full max-h-full object-contain cursor-zoom-in"} />
      </div>
    </div>,
    document.body,
  );
};
