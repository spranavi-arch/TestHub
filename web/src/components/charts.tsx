import clsx from "clsx";
import { Download } from "lucide-react";
import { useState, type ReactNode } from "react";

import type { ResultStatus, StatusCount } from "../api/types";

/** A number tile. `onClick` makes it a filter button. */
export function Stat({
  label,
  value,
  children,
  onClick,
  swatch,
  active,
}: {
  label: string;
  value: string;
  children?: ReactNode;
  onClick?: () => void;
  swatch?: string;
  active?: boolean;
}) {
  const body = (
    <>
      <p className="flex items-center gap-1.5 text-xs font-medium text-muted">
        {swatch && (
          <span
            className="size-2 rounded-full"
            style={{ backgroundColor: swatch }}
            aria-hidden
          />
        )}
        {label}
      </p>
      <p className="mt-1 text-2xl font-semibold tabular-nums">{value}</p>
      {children && <p className="mt-0.5 text-xs text-muted">{children}</p>}
    </>
  );
  const cls = clsx(
    "rounded-lg border bg-surface p-4 text-left",
    active ? "border-brand ring-2 ring-brand/25" : "border-border",
  );
  return onClick ? (
    <button
      type="button"
      onClick={onClick}
      className={clsx(cls, "hover:border-brand")}
    >
      {body}
    </button>
  ) : (
    <div className={cls}>{body}</div>
  );
}

export function Card({
  title,
  subtitle,
  action,
  children,
  className,
}: {
  title: string;
  subtitle?: string;
  action?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section
      className={clsx(
        "min-w-0 rounded-lg border border-border bg-surface p-4",
        className,
      )}
    >
      <div className="mb-3 flex items-start gap-3">
        <div className="mr-auto">
          <h2 className="text-sm font-semibold">{title}</h2>
          {subtitle && <p className="text-xs text-muted">{subtitle}</p>}
        </div>
        {action}
      </div>
      {children}
    </section>
  );
}

/** A small "Download CSV" icon link (the server sends the file). */
export function CsvLink({ href, label }: { href: string; label: string }) {
  return (
    <a
      href={href}
      download
      className="inline-flex size-6 items-center justify-center rounded text-muted hover:bg-surface-2 hover:text-fg"
      aria-label={`Download ${label} as CSV`}
      title="Download CSV"
    >
      <Download className="size-3.5" aria-hidden />
    </a>
  );
}

/** A card with a chart and its table view, switched by a "Show as table" link. */
export function ChartCard({
  title,
  subtitle,
  chart,
  table,
  empty,
  className,
  download,
}: {
  title: string;
  subtitle?: string;
  chart: ReactNode;
  table: ReactNode;
  empty?: string | false;
  className?: string;
  /** URL of the card's CSV download. */
  download?: string;
}) {
  const [asTable, setAsTable] = useState(false);
  return (
    <Card
      title={title}
      subtitle={subtitle}
      className={className}
      action={
        !empty && (
          <div className="flex items-center gap-2">
            <button
              type="button"
              className="text-xs font-medium whitespace-nowrap text-brand hover:underline"
              onClick={() => setAsTable((v) => !v)}
            >
              {asTable ? "Show chart" : "Show as table"}
            </button>
            {download && <CsvLink href={download} label={title} />}
          </div>
        )
      }
    >
      {empty ? (
        <p className="py-6 text-center text-sm text-muted">{empty}</p>
      ) : asTable ? (
        <div className="max-h-72 overflow-y-auto">{table}</div>
      ) : (
        chart
      )}
    </Card>
  );
}

/** One horizontal bar split by status (no donut), with a 2px surface gap between segments. */
export function StackedStatusBar({
  counts,
  byId,
  className,
}: {
  counts: StatusCount[];
  byId: Map<string, ResultStatus>;
  className?: string;
}) {
  const total = counts.reduce((n, c) => n + c.count, 0);
  const label = counts
    .map((c) => `${byId.get(c.status_id)?.name ?? "?"}: ${c.count}`)
    .join(", ");
  return (
    <div
      className={clsx(
        "flex h-3 gap-0.5 overflow-hidden rounded bg-surface-2",
        className,
      )}
      role="img"
      aria-label={label || "Nothing yet"}
      title={label}
    >
      {total > 0 &&
        counts.map((c) => (
          <span
            key={c.status_id}
            className="first:rounded-l last:rounded-r"
            style={{
              width: `${(100 * c.count) / total}%`,
              backgroundColor: byId.get(c.status_id)?.color,
            }}
          />
        ))}
    </div>
  );
}

/** Status names with their counts (identity is never colour alone). */
export function StatusLegend({
  counts,
  byId,
  onSelect,
}: {
  counts: StatusCount[];
  byId: Map<string, ResultStatus>;
  onSelect?: (statusId: string) => void;
}) {
  const total = counts.reduce((n, c) => n + c.count, 0);
  return (
    <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs">
      {counts.map((c) => {
        const s = byId.get(c.status_id);
        const inner = (
          <>
            <span
              className="size-2 rounded-full"
              style={{ backgroundColor: s?.color }}
              aria-hidden
            />
            <span className="text-muted">{s?.name}</span>
            <span className="font-medium tabular-nums">{c.count}</span>
            {total > 0 && (
              <span className="text-muted tabular-nums">
                ({Math.round((100 * c.count) / total)}%)
              </span>
            )}
          </>
        );
        return onSelect ? (
          <button
            key={c.status_id}
            type="button"
            className="inline-flex items-center gap-1.5 hover:underline"
            onClick={() => onSelect(c.status_id)}
          >
            {inner}
          </button>
        ) : (
          <span key={c.status_id} className="inline-flex items-center gap-1.5">
            {inner}
          </span>
        );
      })}
    </div>
  );
}

/** Horizontal bars in one hue, value labelled at the end. For ranked lists (suites, people). */
export function BarList({
  rows,
  max,
  format = (v) => String(v),
}: {
  rows: { key: string; label: string; value: number; note?: string }[];
  max?: number;
  format?: (v: number) => string;
}) {
  const top = max ?? Math.max(1, ...rows.map((r) => r.value));
  return (
    <ul className="space-y-2">
      {rows.map((r) => (
        <li
          key={r.key}
          className="grid grid-cols-[minmax(6rem,12rem)_1fr_auto] items-center gap-3 text-sm"
          title={r.note ? `${r.label}: ${r.note}` : undefined}
        >
          <span className="truncate">{r.label}</span>
          <span className="h-2.5 overflow-hidden rounded bg-surface-2">
            <span
              className="block h-full rounded bg-chart-1"
              style={{ width: `${(100 * r.value) / top}%` }}
            />
          </span>
          <span className="text-right text-xs tabular-nums">
            {format(r.value)}
            {r.note && <span className="ml-1 text-muted">{r.note}</span>}
          </span>
        </li>
      ))}
    </ul>
  );
}

export function shortDay(day: string) {
  const [y, m, d] = day.split("-").map(Number);
  return new Intl.DateTimeFormat(undefined, {
    month: "short",
    day: "numeric",
  }).format(new Date(y, m - 1, d));
}

export const RANGES = [7, 30, 90] as const;

/** The 7 / 30 / 90 days switch. */
export function RangeToggle({
  days,
  onChange,
  busy,
}: {
  days: number;
  onChange: (days: number) => void;
  busy?: boolean;
}) {
  return (
    <div
      role="radiogroup"
      aria-label="Date range"
      className={clsx(
        "inline-flex rounded-md border border-border bg-surface p-0.5",
        busy && "opacity-70",
      )}
    >
      {RANGES.map((d) => (
        <button
          key={d}
          type="button"
          role="radio"
          aria-checked={days === d}
          onClick={() => onChange(d)}
          className={clsx(
            "rounded px-3 py-1 text-xs font-medium",
            days === d ? "bg-brand text-white" : "text-muted hover:text-fg",
          )}
        >
          {d} days
        </button>
      ))}
    </div>
  );
}
