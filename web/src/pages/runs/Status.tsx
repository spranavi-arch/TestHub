import clsx from "clsx";

import type { ResultStatus, Run } from "../../api/types";

export function StatusPill({
  status,
  className,
}: {
  status?: ResultStatus;
  className?: string;
}) {
  if (!status) return null;
  return (
    <span
      className={clsx(
        "inline-flex items-center gap-1.5 rounded-full border border-border px-2 py-0.5 text-xs font-medium whitespace-nowrap",
        className,
      )}
    >
      <span
        className="size-2 rounded-full"
        style={{ backgroundColor: status.color }}
        aria-hidden
      />
      {status.name}
    </span>
  );
}

/** One bar split by status, in status order. */
export function StatusBar({
  run,
  byId,
  className,
}: {
  run: Pick<Run, "counts" | "total">;
  byId: Map<string, ResultStatus>;
  className?: string;
}) {
  const label = run.counts
    .map((c) => `${byId.get(c.status_id)?.name ?? "?"}: ${c.count}`)
    .join(", ");
  return (
    <div
      className={clsx(
        "flex h-2 overflow-hidden rounded-full bg-surface-2",
        className,
      )}
      role="img"
      aria-label={label || "No test cases"}
      title={label}
    >
      {run.total > 0 &&
        run.counts.map((c) => (
          <span
            key={c.status_id}
            style={{
              width: `${(100 * c.count) / run.total}%`,
              backgroundColor: byId.get(c.status_id)?.color,
            }}
          />
        ))}
    </div>
  );
}

/** Counts per status, e.g. "● Passed 12  ● Failed 3". */
export function StatusCounts({
  run,
  byId,
}: {
  run: Pick<Run, "counts">;
  byId: Map<string, ResultStatus>;
}) {
  return (
    <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs">
      {run.counts.map((c) => {
        const s = byId.get(c.status_id);
        return (
          <span key={c.status_id} className="inline-flex items-center gap-1.5">
            <span
              className="size-2 rounded-full"
              style={{ backgroundColor: s?.color }}
              aria-hidden
            />
            <span className="text-muted">{s?.name}</span>
            <span className="font-medium tabular-nums">{c.count}</span>
          </span>
        );
      })}
    </div>
  );
}

/** The latest results of a case across runs, oldest first. Empty slots show as hollow dots. */
export function TrendDots({
  trend,
  byId,
  length = 5,
}: {
  trend: string[];
  byId: Map<string, ResultStatus>;
  length?: number;
}) {
  const label = trend.length
    ? `Last results: ${trend.map((id) => byId.get(id)?.name ?? "?").join(", ")}`
    : "No results yet";
  return (
    <span
      className="inline-flex items-center gap-1"
      role="img"
      aria-label={label}
      title={label}
    >
      {Array.from({ length }, (_, i) => {
        const id = trend[trend.length - length + i];
        const s = id ? byId.get(id) : undefined;
        return s ? (
          <span
            key={i}
            className="size-2 rounded-full"
            style={{ backgroundColor: s.color }}
          />
        ) : (
          <span key={i} className="size-2 rounded-full border border-border" />
        );
      })}
    </span>
  );
}
