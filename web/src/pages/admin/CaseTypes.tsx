import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  ArrowDown,
  ArrowUp,
  Check,
  Pencil,
  Plus,
  Trash2,
  X,
} from "lucide-react";
import { useState } from "react";

import { api, errorText } from "../../api/client";
import { keys, useAdminCaseTypes } from "../../api/hooks";
import type { CaseTypeAdmin } from "../../api/types";
import { Button } from "../../components/ui/Button";
import { Field, FormError } from "../../components/ui/Field";
import { Input, Select } from "../../components/ui/Input";
import { Modal } from "../../components/ui/Modal";
import { PageSpinner } from "../../components/ui/Spinner";
import { useToast } from "../../components/ui/Toast";
import { PageHeader } from "../PageHeader";

export function AdminCaseTypes() {
  const { data: types, isPending } = useAdminCaseTypes();
  const [newName, setNewName] = useState("");
  const [renaming, setRenaming] = useState<{ id: string; name: string } | null>(
    null,
  );
  const [deleting, setDeleting] = useState<CaseTypeAdmin | null>(null);
  const queryClient = useQueryClient();
  const toast = useToast();
  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: keys.adminCaseTypes });
    queryClient.invalidateQueries({ queryKey: keys.caseTypes });
  };

  const add = useMutation({
    mutationFn: () =>
      api("/admin/case-types", { method: "POST", body: { name: newName } }),
    onSuccess: () => {
      refresh();
      setNewName("");
      toast("Type added");
    },
  });
  const rename = useMutation({
    mutationFn: (r: { id: string; name: string }) =>
      api(`/admin/case-types/${r.id}`, {
        method: "PATCH",
        body: { name: r.name },
      }),
    onSuccess: () => {
      refresh();
      setRenaming(null);
    },
  });
  const reorder = useMutation({
    mutationFn: (ids: string[]) =>
      api("/admin/case-types/reorder", { method: "POST", body: { ids } }),
    onSettled: refresh,
    onError: (e) => toast(errorText(e), "error"),
  });

  if (isPending || !types) return <PageSpinner />;
  const move = (i: number, d: number) => {
    const ids = types.map((t) => t.id);
    const [id] = ids.splice(i, 1);
    ids.splice(i + d, 0, id);
    reorder.mutate(ids);
  };

  return (
    <div className="max-w-3xl">
      <PageHeader
        title="Test case types"
        subtitle="The types people choose on a test case, such as Functional or Regression."
      />
      <FormError message={rename.error ? errorText(rename.error) : null} />
      <ul className="mt-3 divide-y divide-border rounded-lg border border-border bg-surface">
        {types.map((t, i) => (
          <li key={t.id} className="flex items-center gap-3 px-4 py-2.5">
            {renaming?.id === t.id ? (
              <form
                className="flex flex-1 items-center gap-2"
                onSubmit={(e) => {
                  e.preventDefault();
                  rename.mutate(renaming);
                }}
              >
                <Input
                  autoFocus
                  aria-label={`New name for ${t.name}`}
                  maxLength={120}
                  className="max-w-xs"
                  value={renaming.name}
                  onChange={(e) =>
                    setRenaming({ id: t.id, name: e.target.value })
                  }
                />
                <Button
                  type="submit"
                  size="sm"
                  loading={rename.isPending}
                  disabled={!renaming.name.trim()}
                >
                  <Check className="size-4" /> Save
                </Button>
                <Button
                  type="button"
                  size="sm"
                  variant="ghost"
                  onClick={() => setRenaming(null)}
                >
                  <X className="size-4" /> Cancel
                </Button>
              </form>
            ) : (
              <>
                <span className="flex-1 font-medium">{t.name}</span>
                <span className="text-xs text-muted">
                  {t.case_count} case{t.case_count === 1 ? "" : "s"}
                </span>
              </>
            )}
            <span className="flex gap-0.5">
              <IconButton
                label={`Move ${t.name} up`}
                disabled={i === 0 || reorder.isPending}
                onClick={() => move(i, -1)}
              >
                <ArrowUp className="size-4" />
              </IconButton>
              <IconButton
                label={`Move ${t.name} down`}
                disabled={i === types.length - 1 || reorder.isPending}
                onClick={() => move(i, 1)}
              >
                <ArrowDown className="size-4" />
              </IconButton>
              <IconButton
                label={`Rename ${t.name}`}
                onClick={() => setRenaming({ id: t.id, name: t.name })}
              >
                <Pencil className="size-4" />
              </IconButton>
              <IconButton
                label={`Delete ${t.name}`}
                disabled={types.length === 1}
                onClick={() => setDeleting(t)}
              >
                <Trash2 className="size-4" />
              </IconButton>
            </span>
          </li>
        ))}
      </ul>
      <form
        className="mt-4 flex items-end gap-2"
        onSubmit={(e) => {
          e.preventDefault();
          add.mutate();
        }}
      >
        <Field
          label="New type"
          htmlFor="ct-new"
          error={add.error ? errorText(add.error) : null}
        >
          <Input
            id="ct-new"
            className="w-72"
            maxLength={120}
            placeholder="e.g. Exploratory"
            value={newName}
            onChange={(e) => setNewName(e.target.value)}
          />
        </Field>
        <Button
          type="submit"
          loading={add.isPending}
          disabled={!newName.trim()}
        >
          <Plus className="size-4" /> Add type
        </Button>
      </form>
      {deleting && (
        <DeleteType
          type={deleting}
          others={types.filter((t) => t.id !== deleting.id)}
          onClose={() => setDeleting(null)}
          onDone={refresh}
        />
      )}
    </div>
  );
}

function IconButton({
  label,
  disabled,
  onClick,
  children,
}: {
  label: string;
  disabled?: boolean;
  onClick: () => void;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      disabled={disabled}
      onClick={onClick}
      className="rounded p-1.5 text-muted hover:bg-surface-2 hover:text-fg disabled:opacity-30"
    >
      {children}
    </button>
  );
}

function DeleteType({
  type,
  others,
  onClose,
  onDone,
}: {
  type: CaseTypeAdmin;
  others: CaseTypeAdmin[];
  onClose: () => void;
  onDone: () => void;
}) {
  const [moveTo, setMoveTo] = useState(others[0]?.id ?? "");
  const toast = useToast();
  const remove = useMutation({
    mutationFn: () =>
      api(
        `/admin/case-types/${type.id}${type.case_count ? `?move_to=${moveTo}` : ""}`,
        { method: "DELETE" },
      ),
    onSuccess: () => {
      onDone();
      toast(`Type "${type.name}" deleted`);
      onClose();
    },
  });
  return (
    <Modal
      open
      onOpenChange={(open) => !open && onClose()}
      title={`Delete "${type.name}"?`}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button
            variant="danger"
            loading={remove.isPending}
            onClick={() => remove.mutate()}
          >
            Delete type
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <FormError message={remove.error ? errorText(remove.error) : null} />
        {type.case_count ? (
          <Field
            label={`Move its ${type.case_count} test case${type.case_count === 1 ? "" : "s"} to`}
            htmlFor="ct-move"
            hint="Each moved case gets a new version, so its history shows the change."
          >
            <Select
              id="ct-move"
              value={moveTo}
              onChange={(e) => setMoveTo(e.target.value)}
            >
              {others.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name}
                </option>
              ))}
            </Select>
          </Field>
        ) : (
          <p className="text-sm">No test cases use this type.</p>
        )}
      </div>
    </Modal>
  );
}
