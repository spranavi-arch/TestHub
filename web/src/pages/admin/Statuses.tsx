import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, Plus } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";

import { api, errorText } from "../../api/client";
import { keys, useStatuses } from "../../api/hooks";
import type { ResultStatus } from "../../api/types";
import { Button } from "../../components/ui/Button";
import { Field, FormError } from "../../components/ui/Field";
import { Checkbox, Input } from "../../components/ui/Input";
import { Modal } from "../../components/ui/Modal";
import { PageSpinner } from "../../components/ui/Spinner";
import { useToast } from "../../components/ui/Toast";
import { PageHeader } from "../PageHeader";

const BUILT_IN = 5;
const MAX_CUSTOM = 5;
const isCustom = (s: ResultStatus) => s.slot > BUILT_IN;

export function AdminStatuses() {
  const { data, isPending } = useStatuses();
  const active = (data ?? []).filter((s) => s.is_active);
  const inactive = (data ?? []).filter((s) => !s.is_active);
  const customCount = (data ?? []).filter(isCustom).length;
  const [rows, setRows] = useState<ResultStatus[]>([]);
  const [adding, setAdding] = useState(false);
  const queryClient = useQueryClient();
  const toast = useToast();
  const refresh = () =>
    queryClient.invalidateQueries({ queryKey: keys.statuses });

  useEffect(() => {
    if (data) setRows(data.filter((s) => s.is_active));
  }, [data]);

  const dirty = JSON.stringify(rows) !== JSON.stringify(active);
  const save = useMutation({
    mutationFn: () =>
      api<ResultStatus[]>("/admin/result-statuses", {
        method: "PUT",
        body: {
          statuses: rows.map(({ id, name, color }) => ({ id, name, color })),
        },
      }),
    onSuccess: () => {
      refresh();
      toast("Statuses saved");
    },
  });
  const patch = useMutation({
    mutationFn: ({
      id,
      ...body
    }: {
      id: string;
      is_final?: boolean;
      is_active?: boolean;
    }) =>
      api<ResultStatus>(`/admin/result-statuses/${id}`, {
        method: "PATCH",
        body,
      }),
    onSuccess: (s, vars) => {
      refresh();
      if (vars.is_active === false) toast(`${s.name} deactivated`);
      else if (vars.is_active) toast(`${s.name} is back`);
    },
    onError: (e) => toast(errorText(e), "error"),
  });

  if (isPending) return <PageSpinner />;

  const update = (id: string, change: Partial<ResultStatus>) =>
    setRows((all) => all.map((r) => (r.id === id ? { ...r, ...change } : r)));
  const move = (i: number, d: number) =>
    setRows((all) => {
      const next = [...all];
      const [item] = next.splice(i, 1);
      next.splice(i + d, 0, item);
      return next;
    });
  const busyHint = dirty ? "Save or reset your changes first" : undefined;

  return (
    <div className="max-w-3xl">
      <PageHeader
        title="Result statuses"
        subtitle="Rename, recolour and reorder the statuses testers record. Final statuses count towards a run's % complete."
        actions={
          <>
            <Button
              variant="secondary"
              disabled={dirty || customCount >= MAX_CUSTOM}
              title={
                busyHint ??
                (customCount >= MAX_CUSTOM
                  ? `All ${MAX_CUSTOM} custom statuses are in use`
                  : undefined)
              }
              onClick={() => setAdding(true)}
            >
              <Plus className="size-4" /> Add status
            </Button>
            <Button
              variant="secondary"
              disabled={!dirty}
              onClick={() => setRows(active)}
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
            {isCustom(s) ? (
              <>
                <label
                  className="flex w-36 items-center gap-2 text-xs"
                  title={busyHint}
                >
                  <Checkbox
                    checked={s.is_final}
                    disabled={dirty || patch.isPending}
                    onChange={(e) =>
                      patch.mutate({ id: s.id, is_final: e.target.checked })
                    }
                  />
                  Final: counts as done
                </label>
                <Button
                  size="sm"
                  variant="secondary"
                  disabled={dirty || patch.isPending}
                  title={busyHint}
                  onClick={() => patch.mutate({ id: s.id, is_active: false })}
                >
                  Deactivate
                </Button>
              </>
            ) : (
              <span className="w-36 text-xs text-muted">
                {s.system_key === "untested"
                  ? "Before any result"
                  : s.is_final
                    ? "Final: counts as done"
                    : "Not final"}
              </span>
            )}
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

      {inactive.length > 0 && (
        <section className="mt-6">
          <h2 className="mb-2 text-sm font-semibold">Inactive</h2>
          <p className="mb-2 text-xs text-muted">
            Not offered when recording results. Results that already use them
            keep showing them.
          </p>
          <ul className="divide-y divide-border rounded-lg border border-border bg-surface">
            {inactive.map((s) => (
              <li key={s.id} className="flex items-center gap-3 px-4 py-3">
                <span
                  className="size-3 rounded-sm"
                  style={{ background: s.color }}
                  aria-hidden
                />
                <span className="text-sm">{s.name}</span>
                <span className="text-xs text-muted">
                  {s.is_final ? "Final" : "Not final"}
                </span>
                <Button
                  size="sm"
                  variant="secondary"
                  className="ml-auto"
                  disabled={dirty || patch.isPending}
                  title={busyHint}
                  onClick={() => patch.mutate({ id: s.id, is_active: true })}
                >
                  Reactivate
                </Button>
              </li>
            ))}
          </ul>
        </section>
      )}

      <p className="mt-3 text-xs text-muted">
        The five built-in statuses keep their meaning, so % complete and pass
        rates stay meaningful after a rename. You can add up to {MAX_CUSTOM}{" "}
        custom statuses ({customCount} used). A custom status counts as complete
        when it is final, and never counts as passed or failed.
      </p>

      {adding && (
        <AddStatusModal
          onClose={() => setAdding(false)}
          onAdded={(s) => {
            refresh();
            setAdding(false);
            toast(`${s.name} added`);
          }}
        />
      )}
    </div>
  );
}

function AddStatusModal({
  onClose,
  onAdded,
}: {
  onClose: () => void;
  onAdded: (s: ResultStatus) => void;
}) {
  const [name, setName] = useState("");
  const [color, setColor] = useState("#f59e0b");
  const [isFinal, setIsFinal] = useState(false);
  const add = useMutation({
    mutationFn: () =>
      api<ResultStatus>("/admin/result-statuses", {
        method: "POST",
        body: { name, color, is_final: isFinal },
      }),
    onSuccess: onAdded,
  });
  function submit(e: FormEvent) {
    e.preventDefault();
    add.mutate();
  }
  return (
    <Modal
      open
      onOpenChange={(o) => !o && onClose()}
      title="Add a result status"
      description="Testers can pick it when they record a result."
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button
            type="submit"
            form="add-status"
            loading={add.isPending}
            disabled={!name.trim()}
          >
            Add status
          </Button>
        </>
      }
    >
      <form id="add-status" className="space-y-4" onSubmit={submit}>
        <FormError message={add.error ? errorText(add.error) : null} />
        <Field label="Name" htmlFor="status-name">
          <Input
            id="status-name"
            autoFocus
            maxLength={40}
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        </Field>
        <Field label="Colour" htmlFor="status-color">
          <input
            id="status-color"
            type="color"
            value={color}
            onChange={(e) => setColor(e.target.value)}
            className="size-9 cursor-pointer rounded border border-border bg-surface p-0.5"
          />
        </Field>
        <label className="flex items-start gap-2 text-sm">
          <Checkbox
            className="mt-0.5"
            checked={isFinal}
            onChange={(e) => setIsFinal(e.target.checked)}
          />
          <span>
            Final: counts as complete
            <span className="block text-xs text-muted">
              Like Blocked: the case counts towards % complete, but not as
              passed or failed.
            </span>
          </span>
        </label>
      </form>
    </Modal>
  );
}
