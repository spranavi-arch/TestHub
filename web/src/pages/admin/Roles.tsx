import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Pencil, Plus, Trash2 } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";

import { api, errorText } from "../../api/client";
import { keys, usePermissionCatalog, useRoles } from "../../api/hooks";
import type { Role } from "../../api/types";
import { Badge } from "../../components/ui/Badge";
import { Button } from "../../components/ui/Button";
import { Field, FormError } from "../../components/ui/Field";
import { Checkbox, Input } from "../../components/ui/Input";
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
const ACTION_LABELS: Record<string, string> = { view: "View", edit: "Add & edit", delete: "Delete" };

function RoleModal({ role, open, onOpenChange }: { role: Role | null; open: boolean; onOpenChange: (o: boolean) => void }) {
  const catalog = usePermissionCatalog();
  const queryClient = useQueryClient();
  const toast = useToast();
  const [name, setName] = useState("");
  const [perms, setPerms] = useState<Set<string>>(new Set());

  useEffect(() => {
    if (open) {
      setName(role?.name ?? "");
      setPerms(new Set(role?.permissions ?? ["project.view"]));
    }
  }, [open, role]);

  const save = useMutation({
    mutationFn: () => {
      const body = { name, permissions: [...perms] };
      return role
        ? api<Role>(`/admin/roles/${role.id}`, { method: "PATCH", body })
        : api<Role>("/admin/roles", { method: "POST", body });
    },
    onSuccess: (r) => {
      queryClient.invalidateQueries({ queryKey: keys.roles });
      queryClient.invalidateQueries({ queryKey: keys.me });
      toast(role ? `Role ${r.name} saved` : `Role ${r.name} created`);
      onOpenChange(false);
    },
  });

  function toggle(p: string) {
    const next = new Set(perms);
    if (next.has(p)) next.delete(p);
    else next.add(p);
    setPerms(next);
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    save.mutate();
  }

  return (
    <Modal
      open={open}
      onOpenChange={(o) => {
        if (!o) save.reset();
        onOpenChange(o);
      }}
      title={role ? `Edit role: ${role.name}` : "New role"}
      description="A role is a set of permissions. People get one role per project."
      wide
      footer={
        <>
          <Button variant="secondary" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button type="submit" form="role-form" loading={save.isPending}>
            Save role
          </Button>
        </>
      }
    >
      <form id="role-form" onSubmit={submit} className="space-y-5">
        <FormError message={save.error ? errorText(save.error) : null} />
        <Field label="Role name" htmlFor="role-name">
          <Input id="role-name" required maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />
        </Field>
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
                    return (
                      <TD key={p} className="text-center">
                        <Checkbox aria-label={`${AREA_LABELS[area]} ${ACTION_LABELS[action]}`} checked={perms.has(p)} onChange={() => toggle(p)} />
                      </TD>
                    );
                  })}
                </TR>
              ))}
            </tbody>
          </Table>
        )}
        <p className="text-xs text-muted">
          Test cases, runs, issues, requirements and reports arrive in later phases. Permissions set now apply as soon as
          those modules ship.
        </p>
      </form>
    </Modal>
  );
}

export function AdminRoles() {
  const roles = useRoles();
  const queryClient = useQueryClient();
  const toast = useToast();
  const [editing, setEditing] = useState<Role | null>(null);
  const [modalOpen, setModalOpen] = useState(false);

  const remove = useMutation({
    mutationFn: (id: string) => api(`/admin/roles/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: keys.roles });
      toast("Role deleted");
    },
    onError: (e) => toast(errorText(e), "error"),
  });

  return (
    <div className="mx-auto max-w-6xl">
      <PageHeader
        title="Roles"
        subtitle="Decide what people can do in the projects they belong to."
        actions={
          <Button
            onClick={() => {
              setEditing(null);
              setModalOpen(true);
            }}
          >
            <Plus className="size-4" /> New role
          </Button>
        }
      />
      {roles.isPending ? (
        <PageSpinner />
      ) : roles.error ? (
        <FormError message={errorText(roles.error)} />
      ) : (
        <Table>
          <THead>
            <tr>
              <TH>Role</TH>
              <TH>Permissions</TH>
              <TH className="text-right">Assigned</TH>
              <TH className="text-right">Actions</TH>
            </tr>
          </THead>
          <tbody>
            {roles.data.map((r) => (
              <TR key={r.id}>
                <TD>
                  <span className="font-medium">{r.name}</span> {r.is_system && <Badge>Built-in</Badge>}
                </TD>
                <TD className="text-muted">{r.permissions.length} permissions</TD>
                <TD className="text-right tabular-nums">{r.member_count}</TD>
                <TD className="text-right">
                  <div className="flex justify-end gap-2">
                    <Button
                      size="sm"
                      variant="secondary"
                      onClick={() => {
                        setEditing(r);
                        setModalOpen(true);
                      }}
                    >
                      <Pencil className="size-3.5" /> Edit
                    </Button>
                    {!r.is_system && (
                      <Button size="sm" variant="ghost" className="text-danger" onClick={() => remove.mutate(r.id)}>
                        <Trash2 className="size-3.5" /> Delete
                      </Button>
                    )}
                  </div>
                </TD>
              </TR>
            ))}
          </tbody>
        </Table>
      )}
      <RoleModal role={editing} open={modalOpen} onOpenChange={setModalOpen} />
    </div>
  );
}
