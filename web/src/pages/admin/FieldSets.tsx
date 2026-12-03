import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Layers, Pencil, Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";

import { api, errorText } from "../../api/client";
import { keys, useCustomFields, useFieldSets } from "../../api/hooks";
import type { FieldSet } from "../../api/types";
import { Badge } from "../../components/ui/Badge";
import { Button } from "../../components/ui/Button";
import { EmptyState } from "../../components/ui/EmptyState";
import { Field, FormError } from "../../components/ui/Field";
import { Checkbox, Input } from "../../components/ui/Input";
import { Modal } from "../../components/ui/Modal";
import { PageSpinner } from "../../components/ui/Spinner";
import { useToast } from "../../components/ui/Toast";
import { PageHeader } from "../PageHeader";

export function AdminFieldSets() {
  const { data: sets, isPending } = useFieldSets();
  const { data: fields = [] } = useCustomFields(true);
  const [editing, setEditing] = useState<FieldSet | "new" | null>(null);
  if (isPending) return <PageSpinner />;
  const name = new Map(fields.map((f) => [f.id, f.name]));

  return (
    <div className="max-w-4xl">
      <PageHeader
        title="Field sets"
        subtitle="Group test case fields that only some cases need. Picking a set on a case (for example “API”) shows its fields; fields in no set show on every case."
        actions={
          <Button onClick={() => setEditing("new")}>
            <Plus className="size-4" /> Add field set
          </Button>
        }
      />
      {!sets?.length ? (
        <EmptyState
          icon={Layers}
          title="No field sets yet"
          text="Field sets are optional. Without them, every active test case field shows on every case."
          action={
            <Button onClick={() => setEditing("new")}>Add field set</Button>
          }
        />
      ) : (
        <ul className="divide-y divide-border rounded-lg border border-border bg-surface">
          {sets.map((s) => (
            <li key={s.id} className="flex items-center gap-3 px-4 py-3">
              <div className="min-w-0 flex-1">
                <p className="font-medium">{s.name}</p>
                <div className="mt-1 flex flex-wrap gap-1">
                  {s.field_ids.length ? (
                    s.field_ids.map((id) => (
                      <Badge key={id}>{name.get(id) ?? "…"}</Badge>
                    ))
                  ) : (
                    <span className="text-xs text-muted">No fields</span>
                  )}
                </div>
              </div>
              <span className="text-xs text-muted">
                {s.case_count} case{s.case_count === 1 ? "" : "s"}
              </span>
              <button
                type="button"
                aria-label={`Edit ${s.name}`}
                onClick={() => setEditing(s)}
                className="rounded p-1.5 text-muted hover:bg-surface-2 hover:text-fg"
              >
                <Pencil className="size-4" />
              </button>
            </li>
          ))}
        </ul>
      )}
      {editing && (
        <SetEditor
          set={editing === "new" ? null : editing}
          onClose={() => setEditing(null)}
        />
      )}
    </div>
  );
}

function SetEditor({
  set,
  onClose,
}: {
  set: FieldSet | null;
  onClose: () => void;
}) {
  const { data: all = [] } = useCustomFields(true);
  const caseFields = all
    .filter((f) => f.entity === "case")
    .sort((a, b) => a.position - b.position);
  const [name, setName] = useState(set?.name ?? "");
  const [ids, setIds] = useState<string[]>(set?.field_ids ?? []);
  const queryClient = useQueryClient();
  const toast = useToast();
  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: keys.fieldSets });
    queryClient.invalidateQueries({ queryKey: keys.customFields });
  };

  const save = useMutation({
    mutationFn: () =>
      set
        ? api(`/admin/field-sets/${set.id}`, {
            method: "PATCH",
            body: { name, field_ids: ids },
          })
        : api("/admin/field-sets", {
            method: "POST",
            body: { name, field_ids: ids },
          }),
    onSuccess: () => {
      refresh();
      toast(set ? "Field set saved" : "Field set added");
      onClose();
    },
  });
  const remove = useMutation({
    mutationFn: () => api(`/admin/field-sets/${set!.id}`, { method: "DELETE" }),
    onSuccess: () => {
      refresh();
      toast("Field set deleted");
      onClose();
    },
  });

  return (
    <Modal
      open
      onOpenChange={(open) => !open && onClose()}
      title={set ? `Edit ${set.name}` : "Add field set"}
      footer={
        <>
          {set && (
            <Button
              variant="ghost"
              className="mr-auto text-danger"
              loading={remove.isPending}
              onClick={() => {
                const note = set.case_count
                  ? ` ${set.case_count} case${set.case_count === 1 ? "" : "s"} will go back to showing only the fields in no set.`
                  : "";
                if (
                  window.confirm(`Delete the field set "${set.name}"?${note}`)
                )
                  remove.mutate();
              }}
            >
              <Trash2 className="size-4" /> Delete
            </Button>
          )}
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button
            loading={save.isPending}
            disabled={!name.trim()}
            onClick={() => save.mutate()}
          >
            {set ? "Save" : "Add field set"}
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <FormError
          message={
            save.error
              ? errorText(save.error)
              : remove.error
                ? errorText(remove.error)
                : null
          }
        />
        <Field label="Name" htmlFor="fs-name">
          <Input
            id="fs-name"
            autoFocus
            maxLength={120}
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        </Field>
        <fieldset>
          <legend className="mb-1.5 text-sm font-medium">
            Fields in this set
          </legend>
          {caseFields.length === 0 ? (
            <p className="text-sm text-muted">
              No test case fields yet.{" "}
              <Link
                to="/admin/custom-fields"
                className="text-brand hover:underline"
              >
                Add one
              </Link>{" "}
              first.
            </p>
          ) : (
            <div className="max-h-64 space-y-1.5 overflow-y-auto">
              {caseFields.map((f) => (
                <label key={f.id} className="flex items-center gap-2 text-sm">
                  <Checkbox
                    checked={ids.includes(f.id)}
                    onChange={(e) =>
                      setIds(
                        e.target.checked
                          ? [...ids, f.id]
                          : ids.filter((x) => x !== f.id),
                      )
                    }
                  />
                  {f.name}
                  {!f.is_active && (
                    <span className="text-xs text-muted">(inactive)</span>
                  )}
                </label>
              ))}
            </div>
          )}
        </fieldset>
      </div>
    </Modal>
  );
}
