import { Info } from "lucide-react";
import { useState } from "react";

interface InfoPopoverProps {
  title: string;
  description: string;
  formula?: string;
  benchmark?: string;
  align?: "left" | "right";
}

export function InfoPopover({
  title,
  description,
  formula,
  benchmark,
  align = "right",
}: InfoPopoverProps) {
  const [open, setOpen] = useState(false);

  return (
    <span
      className="relative inline-flex items-center"
      onMouseEnter={() => setOpen(true)}
      onMouseLeave={() => setOpen(false)}
    >
      <button
        type="button"
        onClick={(e) => {
          e.stopPropagation();
          setOpen((v) => !v);
        }}
        onBlur={() => setOpen(false)}
        aria-label={`Справка: ${title}`}
        className="rounded-md p-0.5 text-slate-400 transition-colors hover:bg-slate-100 hover:text-blue-600 focus:outline-hidden"
      >
        <Info className="h-3.5 w-3.5" />
      </button>

      {open && (
        <div
          role="tooltip"
          className={`pointer-events-none absolute top-full z-40 mt-1.5 w-72 rounded-xl border border-slate-200 bg-white p-3 text-left shadow-lg ring-1 ring-slate-900/5 ${
            align === "right" ? "right-0" : "left-0"
          }`}
        >
          <div className="text-xs font-bold text-slate-900">{title}</div>
          <p className="mt-1 text-[11px] leading-relaxed font-normal normal-case tracking-normal text-slate-600">
            {description}
          </p>
          {formula && (
            <div className="font-mono-num mt-2 rounded-md border border-slate-200/80 bg-slate-50 px-2 py-1 text-[10px] font-medium normal-case text-blue-800">
              {formula}
            </div>
          )}
          {benchmark && (
            <p className="mt-1.5 text-[10px] leading-snug font-normal normal-case tracking-normal text-slate-500">
              <span className="font-semibold text-slate-700">Ориентир:</span> {benchmark}
            </p>
          )}
        </div>
      )}
    </span>
  );
}
