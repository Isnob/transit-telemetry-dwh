import { ChevronLeft, ChevronRight } from "lucide-react";
import { fmtInt } from "../lib/format";

interface PaginationBarProps {
  total: number;
  limit: number;
  offset: number;
  onChangeOffset: (nextOffset: number) => void;
  itemLabel?: string;
}

export function PaginationBar({
  total,
  limit,
  offset,
  onChangeOffset,
  itemLabel = "записей",
}: PaginationBarProps) {
  if (total <= limit && offset === 0) return null;

  const from = total === 0 ? 0 : offset + 1;
  const to = Math.min(total, offset + limit);
  const totalPages = Math.max(1, Math.ceil(total / limit));
  const currentPage = Math.floor(offset / limit) + 1;

  return (
    <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[#0D1626]/7 bg-[#F7FAFF] px-4 py-2.5 text-xs text-[#4A5872]">
      <span>
        Показаны <b className="font-mono-num text-[#0D1626]">{fmtInt(from)}–{fmtInt(to)}</b> из{" "}
        <b className="font-mono-num text-[#0D1626]">{fmtInt(total)}</b> {itemLabel}
      </span>

      <div className="flex items-center gap-1.5">
        <button
          type="button"
          disabled={offset === 0}
          onClick={() => onChangeOffset(Math.max(0, offset - limit))}
          className="inline-flex items-center gap-1 rounded-full bg-white px-3 py-1 font-semibold text-[#1F2D45] shadow-2xs ring-1 ring-[#0D1626]/8 transition-colors hover:bg-[#EDF2FA] disabled:opacity-40"
        >
          <ChevronLeft className="h-3.5 w-3.5" /> Назад
        </button>
        <span className="font-mono-num px-2 text-[11px] font-semibold text-[#4A5872]">
          Стр. {currentPage} / {totalPages}
        </span>
        <button
          type="button"
          disabled={offset + limit >= total}
          onClick={() => onChangeOffset(offset + limit)}
          className="inline-flex items-center gap-1 rounded-full bg-white px-3 py-1 font-semibold text-[#1F2D45] shadow-2xs ring-1 ring-[#0D1626]/8 transition-colors hover:bg-[#EDF2FA] disabled:opacity-40"
        >
          Вперёд <ChevronRight className="h-3.5 w-3.5" />
        </button>
      </div>
    </div>
  );
}
