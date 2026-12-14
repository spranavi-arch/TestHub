import { ChevronLeft, ChevronRight } from "lucide-react";
import { useState } from "react";

import { Button } from "./ui/Button";
import { Select } from "./ui/Input";

export const PAGE_SIZES = [25, 50, 100, 200, 500];

/** A page size remembered in this browser, per table (4F). */
export function usePageSize(table: string, fallback = 50) {
  const key = `testhub.pageSize.${table}`;
  const [size, setSize] = useState(() => {
    const saved = Number(localStorage.getItem(key));
    return PAGE_SIZES.includes(saved) ? saved : fallback;
  });
  return [
    size,
    (next: number) => {
      localStorage.setItem(key, String(next));
      setSize(next);
    },
  ] as const;
}

/** "1–50 of 1,240", previous and next, and how many rows a page shows. Pages count from 0. */
export function Pager({
  total,
  page,
  pageSize,
  onPage,
  onPageSize,
  label = "cases",
}: {
  total: number;
  page: number;
  pageSize: number;
  onPage: (page: number) => void;
  onPageSize: (size: number) => void;
  label?: string;
}) {
  const pages = Math.max(1, Math.ceil(total / pageSize));
  const first = total ? page * pageSize + 1 : 0;
  const last = Math.min(total, (page + 1) * pageSize);
  return (
    <div className="flex flex-wrap items-center gap-3 text-sm" role="navigation" aria-label="Pages">
      <span className="text-muted" aria-live="polite">
        {first.toLocaleString()}–{last.toLocaleString()} of {total.toLocaleString()} {label}
      </span>
      <label className="ml-auto flex items-center gap-1.5 text-muted">
        Per page
        <Select
          aria-label="Rows per page"
          className="h-8 w-24"
          value={pageSize}
          onChange={(e) => {
            const size = Number(e.target.value);
            onPageSize(size);
            onPage(Math.floor((page * pageSize) / size)); // keep the first row in view
          }}
        >
          {PAGE_SIZES.map((s) => (
            <option key={s} value={s}>
              {s}
            </option>
          ))}
        </Select>
      </label>
      <div className="flex items-center gap-1">
        <Button
          type="button"
          size="sm"
          variant="ghost"
          aria-label="Previous page"
          disabled={page <= 0}
          onClick={() => onPage(page - 1)}
        >
          <ChevronLeft className="size-4" />
        </Button>
        <span className="min-w-16 text-center text-muted">
          {page + 1} / {pages}
        </span>
        <Button
          type="button"
          size="sm"
          variant="ghost"
          aria-label="Next page"
          disabled={page >= pages - 1}
          onClick={() => onPage(page + 1)}
        >
          <ChevronRight className="size-4" />
        </Button>
      </div>
    </div>
  );
}
