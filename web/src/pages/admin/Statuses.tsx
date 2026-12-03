import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ArrowDown, ArrowUp } from "lucide-react";
import { useEffect, useState } from "react";

import { api, errorText } from "../../api/client";
import { keys, useStatuses } from "../../api/hooks";
import type { ResultStatus } from "../../api/types";
import { Button } from "../../components/ui/Button";
import { FormError } from "../../components/ui/Field";
import { Input } from "../../components/ui/Input";
import { PageSpinner } from "../../components/ui/Spinner";
import { useToast } from "../../components/ui/Toast";
import { PageHeader } from "../PageHeader";

export function AdminStatuses() {
  const { data, isPending } = useStatuses();
  const [rows, setRows] = useState<ResultStatus[]>([]);
  const queryClient = useQueryClient();
  const toast = useToast();

  useEffect(() => {
    if (data) setRows(data);
  }, [data]);

  const dirty = JSON.stringify(rows) !== JSON.stringify(data ?? []);
  const save = useMutation({
    mutationFn: () =>
      api<ResultStatus[]>("/admin/result-statuses", {
        method: "PUT",
        body: {
          statuses: rows.map(({ id, name, color }) => ({ id, name, color })),
        },
      }),
    onSuccess: (saved) => {
      queryClient.setQueryData(keys.statuses, saved);
      toast("Statuses saved");
    },
  });

  if (isPending) return <PageSpinner />;

  const update = (id: string, patch: Partial<ResultStatus>) =>
    setRows((all) => all.map((r) => (r.id === id ? { ...r, ...patch } : r)));
  const move = (i: number, d: number) =>
    setRows((all) => {
      const next = [...all];
      const [item] = next.splice(i, 1);
      next.splice(i + d, 0, item);
      return next;
    });

  return (
    <div className="max-w-3xl">
      <PageHeader
        title="Result statuses"
        subtitle="Rename, recolour and reorder the statuses testers record. Final statuses count towards a run's % complete."
        actions={
          <>
            <Button
              variant="secondary"
              disabled={!dirty}
              onClick={() => data && setRows(data)}
            >
              Reset
            </Button>
            <Button
              disabled={!dirty}
              loading={save.isPending}
              onClick={() => save.mutate()}
            >
              Save
            </Button>
          </>
        }
      />
      <FormError message={save.error ? errorText(save.error) : null} />
      <ul className="mt-3 divide-y divide-border rounded-lg border border-border bg-surface">
        {rows.map((s, i) => (
          <li key={s.id} className="flex items-center gap-3 px-4 py-3">
            <input
              type="color"
              aria-label={`Colour of ${s.name}`}
              value={s.color}
              onChange={(e) => update(s.id, { color: e.target.value })}
              className="size-9 cursor-pointer rounded border border-border bg-surface p-0.5"
            />
            <Input
              aria-label={`Name of status ${i + 1}`}
              maxLength={40}
              className="max-w-xs"
              value={s.name}
              onChange={(e) => update(s.id, { name: e.target.value })}
            />
            <span className="w-36 text-xs text-muted">
              {s.system_key === "untested"
                ? "Before any result"
                : s.is_final
                  ? "Final: counts as done"
                  : "Not final"}
            </span>
            <span className="ml-auto flex gap-0.5">
              <button
                type="button"
                aria-label={`Move ${s.name} up`}
                disabled={i === 0}
                onClick={() => move(i, -1)}
                className="rounded p-1.5 text-muted hover:bg-surface-2 disabled:opacity-30"
              >
                <ArrowUp className="size-4" />
              </button>
              <button
                type="button"
                aria-label={`Move ${s.name} down`}
                disabled={i === rows.length - 1}
                onClick={() => move(i, 1)}
                className="rounded p-1.5 text-muted hover:bg-surface-2 disabled:opacity-30"
              >
                <ArrowDown className="size-4" />
              </button>
            </span>
          </li>
        ))}
      </ul>
      <p className="mt-3 text-xs text-muted">
        Which statuses are final is fixed, so % complete stays meaningful after
        a rename. Adding statuses comes in a later release.
      </p>
    </div>
  );
}
