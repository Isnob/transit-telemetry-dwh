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
        className="rounded-full p-1 text-[#64748B] transition-colors hover:bg-[var(--hue-container)]/70 hover:text-[var(--hue-accent)] focus:outline-hidden"
      >
        <Info className="h-3.5 w-3.5" />
      </button>

      {open && (
        <div
          role="tooltip"
          className={`pointer-events-none absolute top-full z-40 mt-2 w-72 rounded-2xl border border-[#0D1626]/10 bg-white p-3.5 text-left shadow-[0_14px_34px_-8px_rgba(13,22,38,0.18)] ${
            align === "right" ? "right-0" : "left-0"
          }`}
        >
          <div className="text-xs font-bold text-[#0D1626]">{title}</div>
          <p className="mt-1 text-[11px] leading-relaxed font-normal normal-case tracking-normal text-[#4A5872]">
            {description}
          </p>
          {formula && (
            <div className="font-mono-num mt-2 rounded-xl bg-[#EDF2FA] px-2.5 py-1.5 text-[10px] font-semibold normal-case text-[#041E49]">
              {formula}
            </div>
          )}
          {benchmark && (
            <p className="mt-2 text-[10px] leading-snug font-normal normal-case tracking-normal text-[#5B6B85]">
              <span className="font-semibold text-[#0D1626]">Ориентир:</span> {benchmark}
            </p>
          )}
        </div>
      )}
    </span>
  );
}
