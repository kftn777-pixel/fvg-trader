import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Maximize2, X } from "lucide-react";

const FULL_PAD = 96;

/** Any chart with a «на весь экран» button. children: a node, or (full, fullHeight) => node for charts that need a pixel height. */
export const ChartBox = ({ className = "", style, testId = "chart", title = "График", btnClass = "top-1 right-1", onEsc, children }) => {
  const [full, setFull] = useState(false);
  const esc = useRef(onEsc);
  esc.current = onEsc;
  const [h, setH] = useState(() => window.innerHeight - FULL_PAD);
  useEffect(() => {
    if (!full) return undefined;
    const k = (e) => { if (e.key === "Escape") { e.stopPropagation(); e.preventDefault(); if (!esc.current?.()) setFull(false); } };
    const rs = () => setH(window.innerHeight - FULL_PAD);
    window.addEventListener("keydown", k, true);
    window.addEventListener("resize", rs);
    document.body.style.overflow = "hidden";
    return () => { window.removeEventListener("keydown", k, true); window.removeEventListener("resize", rs); document.body.style.overflow = ""; };
  }, [full]);
  const body = (f) => (typeof children === "function" ? children(f, h) : children);
  return (
    <div className={`relative group ${className}`} style={style} data-testid={testId}>
      <button type="button" data-testid={`${testId}-expand`} title="На весь экран" aria-label="На весь экран" onClick={() => setFull(true)}
        className={`absolute ${btnClass} z-20 h-7 w-7 grid place-items-center bg-[#0a0a0a]/85 border border-[#262626] text-neutral-400 hover:text-white hover:border-neutral-500 opacity-60 group-hover:opacity-100 transition-opacity duration-150`}>
        <Maximize2 className="w-3.5 h-3.5" />
      </button>
      {!full && body(false)}
      {full && createPortal(
        <div data-testid={`${testId}-full`} className="fixed inset-0 z-[1000] bg-[#0a0a0a] flex flex-col pointer-events-auto" onClick={(e) => e.stopPropagation()}>
          <div className="h-12 shrink-0 flex items-center gap-3 px-4 border-b border-[#222]">
            <span className="text-sm text-neutral-300 truncate" data-testid={`${testId}-full-title`}>{title}</span>
            <button type="button" data-testid={`${testId}-full-close`} onClick={() => setFull(false)} title="Закрыть (Esc)"
              className="ml-auto h-9 w-9 grid place-items-center bg-[#111] border border-[#333] hover:border-neutral-400 text-white transition-colors duration-150"><X className="w-4 h-4" /></button>
          </div>
          <div className="flex-1 min-h-0 p-4">{body(true)}</div>
        </div>,
        document.body,
      )}
    </div>
  );
};
