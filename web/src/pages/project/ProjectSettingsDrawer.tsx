import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Trash2, UserPlus, X } from "lucide-react";
import { useEffect, useMemo, useState, type FormEvent } from "react";
import { useNavigate } from "react-router";

import { api, errorText } from "../../api/client";
import { keys, useDirectory, useMembers, useRoles } from "../../api/hooks";
import type { Member, Project } from "../../api/types";
import { Avatar } from "../../components/ui/Badge";
import { Button } from "../../components/ui/Button";
import { Drawer } from "../../components/ui/Drawer";
import { Field, FormError } from "../../components/ui/Field";
import { Input, Select, Textarea } from "../../components/ui/Input";
import { Modal } from "../../components/ui/Modal";
import { useToast } from "../../components/ui/Toast";

interface Props {
  project: Project;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

type Row = { user_id: string; role_id: string };

export function ProjectSettingsDrawer({ project, open, onOpenChange }: Props) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const navigate = useNavigate();
  const canDelete = project.my_permissions.includes("project.delete");

  // ---------------------------------------------------------------- details
  const [details, setDetails] = useState({ name: project.name, key: project.key, description: project.description });
  useEffect(() => {
    if (open) setDetails({ name: project.name, key: project.key, description: project.description });
  }, [open, project]);

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: keys.project(project.id) });
    queryClient.invalidateQueries({ queryKey: keys.projects });
    queryClient.invalidateQueries({ queryKey: keys.me });
  };

  const saveDetails = useMutation({
    mutationFn: () => api<Project>(`/projects/${project.id}`, { method: "PATCH", body: details }),
    onSuccess: () => {
      invalidate();
      toast("Project details saved");
    },
  });

  // ---------------------------------------------------------------- members
  const members = useMembers(project.id);
  const directory = useDirectory();
  const roles = useRoles();
  const [rows, setRows] = useState<Row[]>([]);
  const [newUser, setNewUser] = useState("");
  const [newRole, setNewRole] = useState("");

  useEffect(() => {
    if (open && members.data) setRows(members.data.map((m: Member) => ({ user_id: m.user_id, role_id: m.role_id })));
  }, [open, members.data]);

  useEffect(() => {
    if (!newRole && roles.data?.length) setNewRole(roles.data.find((r) => r.name === "Tester")?.id ?? roles.data[0].id);
  }, [roles.data, newRole]);

  const usersById = useMemo(() => new Map(directory.data?.map((u) => [u.id, u])), [directory.data]);
  const available = (directory.data ?? []).filter((u) => u.is_active && !rows.some((r) => r.user_id === u.id));
  const dirty =
    JSON.stringify(rows) !== JSON.stringify(members.data?.map((m) => ({ user_id: m.user_id, role_id: m.role_id })) ?? []);

  const saveMembers = useMutation({
    mutationFn: () => api<Member[]>(`/projects/${project.id}/members`, { method: "PUT", body: { members: rows } }),
    onSuccess: (data) => {
      queryClient.setQueryData(keys.members(project.id), data);
      queryClient.invalidateQueries({ queryKey: keys.activity(project.id) });
      invalidate();
      toast("Members updated");
    },
  });

  // ---------------------------------------------------------------- delete
  const [confirmDelete, setConfirmDelete] = useState(false);
  const remove = useMutation({
    mutationFn: () => api(`/projects/${project.id}`, { method: "DELETE" }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: keys.projects });
      queryClient.invalidateQueries({ queryKey: keys.me });
      toast(`Project ${project.name} deleted`);
      navigate("/projects");
    },
  });

  function submitDetails(e: FormEvent) {
    e.preventDefault();
    saveDetails.mutate();
  }

  return (
    <Drawer open={open} onOpenChange={onOpenChange} title="Project settings" description={`${project.number}. ${project.name}`}>
      <div className="space-y-10">
        <section>
          <h3 className="mb-4 text-sm font-semibold">Details</h3>
          <form onSubmit={submitDetails} className="space-y-4">
            <FormError message={saveDetails.error ? errorText(saveDetails.error) : null} />
            <Field label="Name" htmlFor="ps-name">
              <Input id="ps-name" required maxLength={120} value={details.name} onChange={(e) => setDetails({ ...details, name: e.target.value })} />
            </Field>
            <Field label="Key" htmlFor="ps-key">
              <Input
                id="ps-key"
                required
                maxLength={10}
                className="font-mono uppercase"
                value={details.key}
                onChange={(e) => setDetails({ ...details, key: e.target.value.toUpperCase().replace(/[^A-Z0-9]/g, "") })}
              />
            </Field>
            <Field label="Description" htmlFor="ps-desc">
              <Textarea id="ps-desc" maxLength={5000} value={details.description} onChange={(e) => setDetails({ ...details, description: e.target.value })} />
            </Field>
            <Button type="submit" loading={saveDetails.isPending}>
              Save details
            </Button>
          </form>
        </section>

        <section>
          <h3 className="mb-1 text-sm font-semibold">Members and roles</h3>
          <p className="mb-4 text-xs text-muted">Each person has one role in this project. Administrators always have full access.</p>
          <FormError message={saveMembers.error ? errorText(saveMembers.error) : null} />
          <ul className="divide-y divide-border rounded-lg border border-border">
            {rows.length === 0 && <li className="px-4 py-3 text-sm text-muted">No members yet.</li>}
            {rows.map((row) => {
              const u = usersById.get(row.user_id);
              return (
                <li key={row.user_id} className="flex items-center gap-3 px-4 py-2.5">
                  <Avatar initials={u?.initials ?? "?"} />
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-medium">{u?.name ?? "Unknown user"}</p>
                    <p className="truncate text-xs text-muted">{u?.email}</p>
                  </div>
                  <Select
                    aria-label={`Role for ${u?.name}`}
                    className="h-8 w-36"
                    value={row.role_id}
                    onChange={(e) =>
                      setRows(rows.map((r) => (r.user_id === row.user_id ? { ...r, role_id: e.target.value } : r)))
                    }
                  >
                    {roles.data?.map((r) => (
                      <option key={r.id} value={r.id}>
                        {r.name}
                      </option>
                    ))}
                  </Select>
                  <button
                    className="rounded p-1 text-muted hover:bg-surface-2 hover:text-danger"
                    aria-label={`Remove ${u?.name}`}
                    onClick={() => setRows(rows.filter((r) => r.user_id !== row.user_id))}
                  >
                    <X className="size-4" />
                  </button>
                </li>
              );
            })}
          </ul>

          <div className="mt-3 flex gap-2">
            <Select aria-label="Person to add" value={newUser} onChange={(e) => setNewUser(e.target.value)} className="flex-1">
              <option value="">{available.length ? "Add a person…" : "Everyone is already a member"}</option>
              {available.map((u) => (
                <option key={u.id} value={u.id}>
                  {u.name} ({u.email})
                </option>
              ))}
            </Select>
            <Select aria-label="Role for new member" value={newRole} onChange={(e) => setNewRole(e.target.value)} className="w-36">
              {roles.data?.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.name}
                </option>
              ))}
            </Select>
            <Button
              variant="secondary"
              disabled={!newUser || !newRole}
              onClick={() => {
                setRows([...rows, { user_id: newUser, role_id: newRole }]);
                setNewUser("");
              }}
            >
              <UserPlus className="size-4" /> Add
            </Button>
          </div>
          <div className="mt-4 flex items-center gap-3">
            <Button disabled={!dirty} loading={saveMembers.isPending} onClick={() => saveMembers.mutate()}>
              Save members
            </Button>
            {dirty && <span className="text-xs text-muted">Unsaved changes</span>}
          </div>
        </section>

        {canDelete && (
          <section className="rounded-lg border border-danger/40 p-4">
            <h3 className="text-sm font-semibold text-danger">Delete project</h3>
            <p className="mt-1 mb-3 text-sm text-muted">
              The project disappears for everyone. Its data is kept (soft delete) so a recycle bin can restore it
              later.
            </p>
            <Button variant="danger" onClick={() => setConfirmDelete(true)}>
              <Trash2 className="size-4" /> Delete project
            </Button>
          </section>
        )}
      </div>

      <Modal
        open={confirmDelete}
        onOpenChange={setConfirmDelete}
        title={`Delete ${project.name}?`}
        description="Everyone loses access to this project."
        footer={
          <>
            <Button variant="secondary" onClick={() => setConfirmDelete(false)}>
              Cancel
            </Button>
            <Button variant="danger" loading={remove.isPending} onClick={() => remove.mutate()}>
              Delete project
            </Button>
          </>
        }
      >
        <FormError message={remove.error ? errorText(remove.error) : null} />
        <p className="text-sm">
          This deletes <b>{project.name}</b> ({project.key}).
        </p>
      </Modal>
    </Drawer>
  );
}
