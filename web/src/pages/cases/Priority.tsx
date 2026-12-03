import clsx from "clsx";

import type { Priority } from "../../api/types";

export const PRIORITIES: { value: Priority; label: string }[] = [
  { value: "critical", label: "Critical" },
  { value: "high", label: "High" },
  { value: "medium", label: "Medium" },
  { value: "low", label: "Low" },
];

const styles: Record<Priority, string> = {
  critical: "bg-danger-soft text-danger",
  high: "bg-amber-100 text-amber-800 dark:bg-amber-500/15 dark:text-amber-300",
  medium: "bg-surface-2 text-fg",
  low: "bg-surface-2 text-muted",
};

export function PriorityBadge({ priority }: { priority: Priority }) {
  return (
    <span
      className={clsx(
        "inline-flex rounded px-1.5 py-0.5 text-xs font-medium whitespace-nowrap",
        styles[priority],
      )}
    >
      {PRIORITIES.find((p) => p.value === priority)?.label}
    </span>
  );
}
