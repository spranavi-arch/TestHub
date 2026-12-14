import { useMutation, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { Plus, Trash2 } from "lucide-react";
import { useEffect, useMemo, useState, type FormEvent } from "react";

import { api, errorText } from "../../api/client";
import { keys, usePermissionCatalog, useRoles } from "../../api/hooks";
import type { Role } from "../../api/types";
import { Badge } from "../../components/ui/Badge";
import { Button } from "../../components/ui/Button";
import { Field, FormError } from "../../components/ui/Field";
import { Checkbox, Input, Select } from "../../components/ui/Input";
import { Modal } from "../../components/ui/Modal";
import { PageSpinner } from "../../components/ui/Spinner";
import { Table, TD, TH, THead, TR } from "../../components/ui/Table";
import { useToast } from "../../components/ui/Toast";
import { PageHeader } from "../PageHeader";

const AREA_LABELS: Record<string, string> = {
  project: "Project",
  test_case: "Test cases",
  test_run: "Test runs",
  dashboard: "Dashboard",
  issue: "Issues",
  requirement: "Requirements",
  report: "Reports",
};
const ACTION_LABELS: Record<string, string> = {
  view: "View",
  edit: "Add & edit",
  delete: "Delete",
};

/** Edit or Delete in an area needs View there, so View is ticked and locked while either is on.
 * The same for a permission another one needs (Reports › View needs Dashboard › View). */
function lockedBy(
  perms: Set<string>,
  p: string,
  implies: Record<string, string>,
): string | null {
  const [area, action] = p.split(".");
  if (action === "view" && (perms.has(`${area}.edit`) || perms.has(`${area}.delete`)))
    return "Needed while Add & edit or Delete is on";
  for (const [from, to] of Object.entries(implies))
    if (to === p && perms.has(from))
      return `Needed while ${AREA_LABELS[from.split(".")[0]] ?? from} › View is on`;
  return null;
}

function sameSet(a: Set<string>, b: string[]) {
  return a.size === b.length && b.every((p) => a.has(p));
}

export function AdminRoles() {
  const roles = useRoles();
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);

  const list = roles.data ?? [];
  const selected = list.find((r) => r.id === selectedId) ?? list[0] ?? null;

  return (
    <div className="mx-auto max-w-6xl">
      <PageHeader
        title="Roles"
        subtitle="Decide what people can do in the projects they belong to. People get one role per project."
        actions={
          <Button onClick={() => setCreating(true)}>
            <Plus className="size-4" /> New role
          </Button>
        }
      />
      {roles.isPending ? (
        <PageSpinner />
      ) : roles.error ? (
        <FormError message={errorText(roles.error)} />
      ) : (
        <div className="flex flex-col gap-4 md:flex-row md:items-start">
          <nav
            aria-label="Roles"
            className="w-full shrink-0 overflow-hidden rounded-lg border border-border bg-surface md:w-60"
          >
            {list.map((r) => (
              <button
                key={r.id}
                type="button"
                aria-current={selected?.id === r.id ? "true" : undefined}
                onClick={() => setSelectedId(r.id)}
                className={clsx(
                  "flex w-full items-center gap-2 border-t border-border px-4 py-3 text-left text-sm first:border-t-0",
                  selected?.id === r.id
                    ? "bg-brand-soft font-medium"
                    : "hover:bg-surface-2",
                )}
              >
                <span className="mr-auto truncate">{r.name}</span>
                <span
                  className="text-xs text-muted tabular-nums"
                  title={`${r.member_count} assignment${r.member_count === 1 ? "" : "s"}`}
                >
                  {r.member_count}
                </span>
              </button>
            ))}
          </nav>
          {selected && (
            <RoleDetail
              key={selected.id}
              role={selected}
              onDeleted={() => setSelectedId(null)}
            />
          )}
        </div>
      )}
      <NewRoleModal
        open={creating}
        onOpenChange={setCreating}
        onCreated={(r) => setSelectedId(r.id)}
      />
    </div>
  );
}

function RoleDetail({
  role,
  onDeleted,
}: {
  role: Role;
  onDeleted: () => void;
}) {
  const catalog = usePermissionCatalog();
  const queryClient = useQueryClient();
  const toast = useToast();
  const [name, setName] = useState(role.name);
  const [perms, setPerms] = useState(() => new Set(role.permissions));
  const [confirmDelete, setConfirmDelete] = useState(false);

  // When the saved role changes (after Save), start again from it.
  useEffect(() => {
    setName(role.name);
    setPerms(new Set(role.permissions));
  }, [role]);

  const dirty = name.trim() !== role.name || !sameSet(perms, role.permissions);

  const save = useMutation({
    mutationFn: () =>
      api<Role>(`/admin/roles/${role.id}`, {
        method: "PATCH",
        body: { name: name.trim(), permissions: [...perms] },
      }),
    onSuccess: (r) => {
      queryClient.invalidateQueries({ queryKey: keys.roles });
      queryClient.invalidateQueries({ queryKey: keys.me });
      toast(`Role ${r.name} saved`);
    },
  });
  const remove = useMutation({
    mutationFn: () => api(`/admin/roles/${role.id}`, { method: "DELETE" }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: keys.roles });
      toast(`Role ${role.name} deleted`);
      setConfirmDelete(false);
      onDeleted();
    },
  });

  function toggle(area: string, action: string) {
    const p = `${area}.${action}`;
    const next = new Set(perms);
    if (next.has(p)) next.delete(p);
    else {
      next.add(p);
      if (action !== "view") next.add(`${area}.view`);
      const implied = catalog.data?.implies?.[p];
      if (implied) next.add(implied);
    }
    setPerms(next);
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    save.mutate();
  }

  return (
    <form
      onSubmit={submit}
      aria-label={`Role ${role.name}`}
      className="min-w-0 flex-1 rounded-lg border border-border bg-surface p-5"
    >
      <div className="mb-4 flex flex-wrap items-end gap-3">
        <Field label="Role name" htmlFor="role-name">
          <Input
            id="role-name"
            required
            maxLength={120}
            className="w-64"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        </Field>
        <div className="mb-2 mr-auto flex items-center gap-2 text-xs text-muted">
          {role.is_system && <Badge>Built-in</Badge>}
          {role.member_count} project assignment
          {role.member_count === 1 ? "" : "s"}
        </div>
        {!role.is_system && (
          <Button
            type="button"
            variant="ghost"
            className="text-danger"
            onClick={() => setConfirmDelete(true)}
          >
            <Trash2 className="size-4" /> Delete
          </Button>
        )}
      </div>
      <FormError message={save.error ? errorText(save.error) : null} />
      {catalog.data && (
        <Table>
          <THead>
            <tr>
              <TH>Area</TH>
              {catalog.data.actions.map((a) => (
                <TH key={a} className="text-center">
                  {ACTION_LABELS[a] ?? a}
                </TH>
              ))}
            </tr>
          </THead>
          <tbody>
            {catalog.data.areas.map((area) => (
              <TR key={area}>
                <TD className="font-medium">{AREA_LABELS[area] ?? area}</TD>
                {catalog.data.actions.map((action) => {
                  const p = `${area}.${action}`;
                  if (!catalog.data.permissions.includes(p))
                    return (
                      <TD key={p} className="text-center text-muted">
                        <span title="Reports are created and downloaded, not edited">
                          –
                        </span>
                      </TD>
                    );
                  const reason = lockedBy(perms, p, catalog.data.implies ?? {});
                  return (
                    <TD key={p} className="text-center">
                      <Checkbox
                        aria-label={`${AREA_LABELS[area] ?? area} ${ACTION_LABELS[action] ?? action}`}
                        checked={perms.has(p) || !!reason}
                        disabled={!!reason}
                        title={reason ?? undefined}
                        onChange={() => toggle(area, action)}
                      />
                    </TD>
                  );
                })}
              </TR>
            ))}
          </tbody>
        </Table>
      )}
      <p className="mt-3 text-xs text-muted">
        Ticking Add & edit or Delete also gives View. Reports › View lets people
        create and download reports for the project, and also gives Dashboard ›
        View. Admins always have every permission.
      </p>
      <div className="mt-4 flex justify-end gap-2">
        <Button
          type="button"
          variant="secondary"
          disabled={!dirty || save.isPending}
          onClick={() => {
            setName(role.name);
            setPerms(new Set(role.permissions));
            save.reset();
          }}
        >
          Reset
        </Button>
        <Button type="submit" disabled={!dirty} loading={save.isPending}>
          Save
        </Button>
      </div>

      <Modal
        open={confirmDelete}
        onOpenChange={setConfirmDelete}
        title={`Delete the ${role.name} role?`}
        footer={
          <>
            <Button variant="secondary" onClick={() => setConfirmDelete(false)}>
              Cancel
            </Button>
            <Button
              variant="danger"
              loading={remove.isPending}
              onClick={() => remove.mutate()}
            >
              Delete role
            </Button>
          </>
        }
      >
        <FormError message={remove.error ? errorText(remove.error) : null} />
        <p className="text-sm">
          A role that is still given to someone in a project can't be deleted.
        </p>
      </Modal>
    </form>
  );
}

function NewRoleModal({
  open,
  onOpenChange,
  onCreated,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  onCreated: (r: Role) => void;
}) {
  const roles = useRoles();
  const [name, setName] = useState("");
  const [copyFrom, setCopyFrom] = useState("");
  const queryClient = useQueryClient();
  const toast = useToast();
  const source = useMemo(
    () => roles.data?.find((r) => r.id === copyFrom),
    [roles.data, copyFrom],
  );

  useEffect(() => {
    if (open) {
      setName("");
      setCopyFrom("");
    }
  }, [open]);

  const create = useMutation({
    mutationFn: () =>
      api<Role>("/admin/roles", {
        method: "POST",
        body: {
          name: name.trim(),
          permissions: source?.permissions ?? ["project.view"],
        },
      }),
    onSuccess: (r) => {
      queryClient.invalidateQueries({ queryKey: keys.roles });
      toast(`Role ${r.name} created`);
      onCreated(r);
      onOpenChange(false);
    },
  });

  return (
    <Modal
      open={open}
      onOpenChange={(o) => {
        if (!o) create.reset();
        onOpenChange(o);
      }}
      title="New role"
      description="Create the role, then choose its permissions."
      footer={
        <>
          <Button variant="secondary" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button type="submit" form="new-role-form" loading={create.isPending}>
            Create role
          </Button>
        </>
      }
    >
      <form
        id="new-role-form"
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          create.mutate();
        }}
      >
        <FormError message={create.error ? errorText(create.error) : null} />
        <Field label="Role name" htmlFor="new-role-name">
          <Input
            id="new-role-name"
            required
            maxLength={120}
            autoFocus
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        </Field>
        <Field label="Start from" htmlFor="new-role-copy">
          <Select
            id="new-role-copy"
            value={copyFrom}
            onChange={(e) => setCopyFrom(e.target.value)}
          >
            <option value="">Project › View only</option>
            {roles.data?.map((r) => (
              <option key={r.id} value={r.id}>
                A copy of {r.name}
              </option>
            ))}
          </Select>
        </Field>
      </form>
    </Modal>
  );
}
