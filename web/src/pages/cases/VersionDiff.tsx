import { diffWords } from "diff";
import clsx from "clsx";

import { useCustomFields, useVersion } from "../../api/hooks";
import type { VersionDetail } from "../../api/types";
import { useFieldValueText } from "../../components/CustomFields";
import { Modal } from "../../components/ui/Modal";
import { Spinner } from "../../components/ui/Spinner";
import { formatDateTime, formatMinutes } from "../../lib/format";
import { PRIORITIES } from "./Priority";

/** Visible text of stored rich text, keeping one line per block. */
export function htmlToText(html: string): string {
  if (!html) return "";
  const doc = new DOMParser().parseFromString(
    html
      .replace(/<\/(p|li|h3|h4|tr|blockquote)>/g, "$&\n")
      .replace(/<br\s*\/?>/g, "\n"),
    "text/html",
  );
  return (doc.body.textContent ?? "")
    .split("\n")
    .map((l) => l.trim())
    .filter(Boolean)
    .join("\n");
}

interface Row {
  label: string;
  before: string;
  after: string;
}

function rows(
  a: VersionDetail,
  b: VersionDetail,
  fieldText: (id: string, value: unknown) => [string, string] | null,
): Row[] {
  const priority = (p: string) =>
    PRIORITIES.find((x) => x.value === p)?.label ?? p;
  const out: Row[] = [
    { label: "Title", before: a.title, after: b.title },
    {
      label: "Priority",
      before: priority(a.priority),
      after: priority(b.priority),
    },
    { label: "Type", before: a.type_name ?? "", after: b.type_name ?? "" },
    {
      label: "Estimate",
      before: formatMinutes(a.estimate_minutes),
      after: formatMinutes(b.estimate_minutes),
    },
    {
      label: "Preconditions",
      before: htmlToText(a.preconditions),
      after: htmlToText(b.preconditions),
    },
  ];
  const steps = Math.max(a.steps.length, b.steps.length);
  for (let i = 0; i < steps; i++) {
    const sa = a.steps[i];
    const sb = b.steps[i];
    out.push({
      label: `Step ${i + 1}`,
      before: htmlToText(sa?.instruction ?? ""),
      after: htmlToText(sb?.instruction ?? ""),
    });
    out.push({
      label: `Step ${i + 1}: expected`,
      before: htmlToText(sa?.expected ?? ""),
      after: htmlToText(sb?.expected ?? ""),
    });
  }
  const ids = new Set([
    ...Object.keys(a.custom_values ?? {}),
    ...Object.keys(b.custom_values ?? {}),
  ]);
  for (const id of ids) {
    const names = fieldText(id, null);
    if (!names) continue; // a deleted field: hidden, as elsewhere
    const [label] = names;
    out.push({
      label,
      before: fieldText(id, a.custom_values?.[id])?.[1] ?? "",
      after: fieldText(id, b.custom_values?.[id])?.[1] ?? "",
    });
  }
  return out.filter((r) => r.before || r.after);
}

function Side({ row, side }: { row: Row; side: "before" | "after" }) {
  const parts = diffWords(row.before, row.after);
  return (
    <div className="text-sm whitespace-pre-wrap">
      {parts.map((p, i) => {
        if (side === "before" && p.added) return null;
        if (side === "after" && p.removed) return null;
        return (
          <span
            key={i}
            className={clsx(
              p.removed &&
                "rounded-sm bg-danger-soft line-through decoration-1",
              p.added && "rounded-sm bg-brand-soft underline decoration-1",
            )}
          >
            {p.value}
          </span>
        );
      })}
      {!(side === "before" ? row.before : row.after) && (
        <span className="text-muted italic">Empty</span>
      )}
    </div>
  );
}

/** Two versions side by side, with word-level changes marked. */
export function CompareModal({
  caseId,
  from,
  to,
  onClose,
}: {
  caseId: string;
  from: number;
  to: number;
  onClose: () => void;
}) {
  const a = useVersion(caseId, from).data;
  const b = useVersion(caseId, to).data;
  const { data: fields = [] } = useCustomFields();
  const valueText = useFieldValueText();
  const fieldText = (id: string, value: unknown): [string, string] | null => {
    const f = fields.find((x) => x.id === id && x.entity === "case");
    if (!f) return null;
    if (value == null) return [f.name, ""];
    if (f.type === "steps" && Array.isArray(value))
      return [
        f.name,
        (value as { instruction?: string; expected?: string }[])
          .map(
            (s, i) =>
              `${i + 1}. ${htmlToText(s.instruction ?? "")}${s.expected ? ` → ${htmlToText(s.expected)}` : ""}`,
          )
          .join("\n"),
      ];
    return [f.name, htmlToText(valueText(f, value))];
  };
  const all = a && b ? rows(a, b, fieldText) : [];
  const changed = all.filter((r) => r.before !== r.after);
  return (
    <Modal
      open
      wide
      onOpenChange={(o) => !o && onClose()}
      title={`Compare version ${from} with version ${to}`}
      description={
        changed.length
          ? `${changed.length} field${changed.length === 1 ? "" : "s"} changed. Unchanged fields are hidden.`
          : undefined
      }
    >
      {!a || !b ? (
        <Spinner className="size-5" />
      ) : changed.length === 0 ? (
        <p className="text-sm text-muted">
          These versions have the same content.
        </p>
      ) : (
        <div className="max-h-[65vh] overflow-y-auto">
          <table className="w-full table-fixed border-collapse text-left">
            <thead className="sticky top-0 bg-surface">
              <tr className="border-b border-border text-xs text-muted">
                <th className="w-32 py-2 pr-3 font-medium">Field</th>
                <th className="py-2 pr-3 font-medium">
                  Version {from}
                  <span className="block font-normal">
                    {a.created_by_name ?? "Someone"},{" "}
                    {formatDateTime(a.created_at)}
                  </span>
                </th>
                <th className="py-2 font-medium">
                  Version {to}
                  <span className="block font-normal">
                    {b.created_by_name ?? "Someone"},{" "}
                    {formatDateTime(b.created_at)}
                  </span>
                </th>
              </tr>
            </thead>
            <tbody>
              {changed.map((r) => (
                <tr key={r.label} className="border-b border-border align-top">
                  <th scope="row" className="py-2 pr-3 text-sm font-medium">
                    {r.label}
                  </th>
                  <td className="py-2 pr-3">
                    <Side row={r} side="before" />
                  </td>
                  <td className="py-2">
                    <Side row={r} side="after" />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="mt-3 flex flex-wrap gap-4 text-xs text-muted">
            <span>
              <span className="rounded-sm bg-danger-soft px-1 line-through">
                removed
              </span>{" "}
              in the older version
            </span>
            <span>
              <span className="rounded-sm bg-brand-soft px-1 underline">
                added
              </span>{" "}
              in the newer version
            </span>
          </p>
        </div>
      )}
    </Modal>
  );
}
