import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Copy, MailPlus, Plus, X } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";

import { api, errorText } from "../../api/client";
import {
  keys,
  useAdminUsers,
  useInvites,
  useMe,
  useProjects,
  useRoles,
} from "../../api/hooks";
import type { AdminUser, Invite } from "../../api/types";
import { Avatar, Badge } from "../../components/ui/Badge";
import { Button } from "../../components/ui/Button";
import { Field, FormError } from "../../components/ui/Field";
import { Checkbox, Input, Select } from "../../components/ui/Input";
import { Modal } from "../../components/ui/Modal";
import { PageSpinner } from "../../components/ui/Spinner";
import { Table, TD, TH, THead, TR } from "../../components/ui/Table";
import { useToast } from "../../components/ui/Toast";
import { formatDate, formatDateTime } from "../../lib/format";
import { PageHeader } from "../PageHeader";

type ProjectRoleRow = { project_id: string; role_id: string };

function InviteModal({
  open,
  onOpenChange,
  invite,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  /** Set to change a pending invitation instead of sending a new one. */
  invite?: Invite | null;
}) {
  const projects = useProjects();
  const roles = useRoles();
  const queryClient = useQueryClient();
  const toast = useToast();
  const [email, setEmail] = useState("");
  const [isAdmin, setIsAdmin] = useState(false);
  const [rows, setRows] = useState<ProjectRoleRow[]>([]);
  const [lastLink, setLastLink] = useState<string | null>(null);
  const editing = !!invite;

  useEffect(() => {
    if (open && invite) {
      setEmail(invite.email);
      setIsAdmin(invite.is_admin);
      setRows(invite.project_roles.map((r) => ({ ...r })));
    }
  }, [open, invite]);

  const defaultRole =
    roles.data?.find((r) => r.name === "Tester")?.id ??
    roles.data?.[0]?.id ??
    "";
  const unusedProjects = (projects.data ?? []).filter(
    (p) => !rows.some((r) => r.project_id === p.id),
  );

  const send = useMutation({
    mutationFn: () =>
      editing
        ? api<Invite>(`/admin/invites/${invite!.id}`, {
            method: "PATCH",
            body: { is_admin: isAdmin, project_roles: rows },
          })
        : api<Invite>("/admin/invites", {
            method: "POST",
            body: { email, is_admin: isAdmin, project_roles: rows },
          }),
    onSuccess: (invite) => {
      queryClient.invalidateQueries({ queryKey: keys.invites });
      if (editing) {
        toast(`Invitation for ${invite.email} updated`);
        close(false);
      } else if (invite.email_sent) {
        toast(`Invitation sent to ${invite.email}`);
        close(false);
      } else {
        toast(
          "The email could not be sent. Copy the link below and share it instead.",
          "error",
        );
        setLastLink(invite.invite_url);
      }
    },
  });

  function close(o: boolean) {
    if (!o) {
      setEmail("");
      setIsAdmin(false);
      setRows([]);
      setLastLink(null);
      send.reset();
    }
    onOpenChange(o);
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    send.mutate();
  }

  return (
    <Modal
      open={open}
      onOpenChange={close}
      title={editing ? "Edit invitation" : "Invite a teammate"}
      description={
        editing
          ? "Change what this person gets when they accept. Their link stays the same, so no new email is sent."
          : "They get an email with a link to set their name and password."
      }
      wide
      footer={
        <>
          <Button variant="secondary" onClick={() => close(false)}>
            Close
          </Button>
          <Button type="submit" form="invite-form" loading={send.isPending}>
            {editing ? (
              "Save changes"
            ) : (
              <>
                <MailPlus className="size-4" /> Send invitation
              </>
            )}
          </Button>
        </>
      }
    >
      <form id="invite-form" onSubmit={submit} className="space-y-5">
        <FormError message={send.error ? errorText(send.error) : null} />
        {lastLink && (
          <div className="flex items-center gap-2 rounded-md border border-border bg-surface-2 p-2 text-xs">
            <code className="flex-1 truncate">{lastLink}</code>
            <Button
              size="sm"
              variant="secondary"
              onClick={() => navigator.clipboard.writeText(lastLink)}
            >
              <Copy className="size-3.5" /> Copy
            </Button>
          </div>
        )}
        <Field label="Email" htmlFor="invite-email">
          <Input
            id="invite-email"
            type="email"
            required
            autoFocus={!editing}
            readOnly={editing}
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
        </Field>
        <label className="flex items-start gap-3 text-sm">
          <Checkbox
            checked={isAdmin}
            onChange={(e) => setIsAdmin(e.target.checked)}
            className="mt-0.5"
          />
          <span>
            <span className="font-medium">Administrator</span>
            <span className="block text-xs text-muted">
              Full access to every project, plus users, roles and settings.
            </span>
          </span>
        </label>

        <div>
          <p className="mb-2 text-sm font-medium">Project access</p>
          {rows.length === 0 && (
            <p className="mb-2 text-xs text-muted">
              Not added to any project yet.
            </p>
          )}
          <div className="space-y-2">
            {rows.map((row, i) => (
              <div key={row.project_id} className="flex gap-2">
                <Select
                  aria-label="Project"
                  className="flex-1"
                  value={row.project_id}
                  onChange={(e) =>
                    setRows(
                      rows.map((r, j) =>
                        j === i ? { ...r, project_id: e.target.value } : r,
                      ),
                    )
                  }
                >
                  {(projects.data ?? [])
                    .filter(
                      (p) =>
                        p.id === row.project_id ||
                        !rows.some((r) => r.project_id === p.id),
                    )
                    .map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.number}. {p.name}
                      </option>
                    ))}
                </Select>
                <Select
                  aria-label="Role"
                  className="w-40"
                  value={row.role_id}
                  onChange={(e) =>
                    setRows(
                      rows.map((r, j) =>
                        j === i ? { ...r, role_id: e.target.value } : r,
                      ),
                    )
                  }
                >
                  {roles.data?.map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.name}
                    </option>
                  ))}
                </Select>
                <button
                  type="button"
                  className="rounded p-2 text-muted hover:bg-surface-2 hover:text-danger"
                  aria-label="Remove project"
                  onClick={() => setRows(rows.filter((_, j) => j !== i))}
                >
                  <X className="size-4" />
                </button>
              </div>
            ))}
          </div>
          <Button
            size="sm"
            variant="secondary"
            className="mt-2"
            disabled={unusedProjects.length === 0 || !defaultRole}
            onClick={() =>
              setRows([
                ...rows,
                { project_id: unusedProjects[0].id, role_id: defaultRole },
              ])
            }
          >
            <Plus className="size-3.5" /> Add project
          </Button>
        </div>
      </form>
    </Modal>
  );
}

export function AdminUsers() {
  const { data: me } = useMe();
  const users = useAdminUsers();
  const invites = useInvites();
  const queryClient = useQueryClient();
  const toast = useToast();
  const [inviteOpen, setInviteOpen] = useState(false);
  const [editingInvite, setEditingInvite] = useState<Invite | null>(null);

  const update = useMutation({
    mutationFn: ({
      id,
      body,
    }: {
      id: string;
      body: Partial<Pick<AdminUser, "is_admin" | "is_active">>;
    }) => api<AdminUser>(`/admin/users/${id}`, { method: "PATCH", body }),
    onSuccess: (u) => {
      queryClient.invalidateQueries({ queryKey: keys.adminUsers });
      queryClient.invalidateQueries({ queryKey: keys.directory });
      toast(`${u.name} updated`);
    },
    onError: (e) => toast(errorText(e), "error"),
  });

  const unlock = useMutation({
    mutationFn: (id: string) =>
      api<AdminUser>(`/admin/users/${id}/unlock`, { method: "POST" }),
    onSuccess: (u) => {
      queryClient.invalidateQueries({ queryKey: keys.adminUsers });
      toast(`${u.name} can sign in again`);
    },
    onError: (e) => toast(errorText(e), "error"),
  });
  const resetLink = useMutation({
    mutationFn: (id: string) =>
      api<{ detail: string }>(`/admin/users/${id}/reset-link`, {
        method: "POST",
      }),
    onSuccess: (r) => toast(r.detail),
    onError: (e) => toast(errorText(e), "error"),
  });

  const revoke = useMutation({
    mutationFn: (id: string) =>
      api(`/admin/invites/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: keys.invites });
      toast("Invitation revoked");
    },
    onError: (e) => toast(errorText(e), "error"),
  });

  return (
    <div className="mx-auto max-w-6xl space-y-8">
      <PageHeader
        title="Users"
        subtitle="Invite people, make them administrators, or deactivate their access."
        actions={
          <Button onClick={() => setInviteOpen(true)}>
            <MailPlus className="size-4" /> Invite user
          </Button>
        }
      />

      {users.isPending ? (
        <PageSpinner />
      ) : users.error ? (
        <FormError message={errorText(users.error)} />
      ) : (
        <Table>
          <THead>
            <tr>
              <TH>Name</TH>
              <TH>Access</TH>
              <TH>Status</TH>
              <TH>Joined</TH>
              <TH className="text-right">Actions</TH>
            </tr>
          </THead>
          <tbody>
            {users.data.map((u) => {
              const self = u.id === me?.user.id;
              const locked =
                u.locked_until !== null &&
                new Date(u.locked_until).getTime() > Date.now();
              return (
                <TR key={u.id}>
                  <TD>
                    <div className="flex items-center gap-3">
                      <Avatar initials={u.initials} />
                      <div>
                        <p className="font-medium">
                          {u.name}{" "}
                          {self && (
                            <span className="text-xs text-muted">(you)</span>
                          )}
                        </p>
                        <p className="text-xs text-muted">{u.email}</p>
                      </div>
                    </div>
                  </TD>
                  <TD>
                    <div className="flex flex-wrap gap-1">
                      {u.is_admin ? (
                        <Badge tone="brand">Administrator</Badge>
                      ) : (
                        <Badge>Member</Badge>
                      )}
                      {u.is_builtin && (
                        <span title="The organisation's shared admin login. It can't be demoted or deactivated, and its password is reset on the server.">
                          <Badge>Built-in</Badge>
                        </span>
                      )}
                    </div>
                  </TD>
                  <TD>
                    {!u.is_active ? (
                      <Badge tone="danger">Deactivated</Badge>
                    ) : locked ? (
                      <span title="Too many wrong passwords">
                        <Badge tone="danger">
                          Locked until{" "}
                          {formatDateTime(u.locked_until!, me?.user.timezone)}
                        </Badge>
                      </span>
                    ) : (
                      <Badge tone="brand">Active</Badge>
                    )}
                  </TD>
                  <TD className="text-muted">
                    {formatDate(u.created_at, me?.user.timezone)}
                  </TD>
                  <TD className="text-right">
                    {!self && (
                      <div className="flex flex-wrap justify-end gap-2">
                        {locked && (
                          <Button
                            size="sm"
                            variant="secondary"
                            loading={
                              unlock.isPending && unlock.variables === u.id
                            }
                            onClick={() => unlock.mutate(u.id)}
                          >
                            Unlock
                          </Button>
                        )}
                        {u.is_active && !u.is_builtin && (
                          <Button
                            size="sm"
                            variant="secondary"
                            title="Email them a link to set a new password (works for 24 hours)"
                            loading={
                              resetLink.isPending &&
                              resetLink.variables === u.id
                            }
                            onClick={() => resetLink.mutate(u.id)}
                          >
                            Send reset link
                          </Button>
                        )}
                        {!u.is_builtin && (
                          <>
                            <Button
                              size="sm"
                              variant="secondary"
                              onClick={() =>
                                update.mutate({
                                  id: u.id,
                                  body: { is_admin: !u.is_admin },
                                })
                              }
                            >
                              {u.is_admin ? "Remove admin" : "Make admin"}
                            </Button>
                            <Button
                              size="sm"
                              variant={u.is_active ? "ghost" : "secondary"}
                              className={
                                u.is_active ? "text-danger" : undefined
                              }
                              onClick={() =>
                                update.mutate({
                                  id: u.id,
                                  body: { is_active: !u.is_active },
                                })
                              }
                            >
                              {u.is_active ? "Deactivate" : "Reactivate"}
                            </Button>
                          </>
                        )}
                      </div>
                    )}
                  </TD>
                </TR>
              );
            })}
          </tbody>
        </Table>
      )}

      <section>
        <h2 className="mb-3 text-base font-semibold">Pending invitations</h2>
        {invites.data?.length ? (
          <Table>
            <THead>
              <tr>
                <TH>Email</TH>
                <TH>Access</TH>
                <TH>Projects</TH>
                <TH>Expires</TH>
                <TH className="text-right">Actions</TH>
              </tr>
            </THead>
            <tbody>
              {invites.data.map((i) => (
                <TR key={i.id}>
                  <TD className="font-medium">{i.email}</TD>
                  <TD>
                    {i.is_admin ? (
                      <Badge tone="brand">Administrator</Badge>
                    ) : (
                      <Badge>Member</Badge>
                    )}
                  </TD>
                  <TD className="tabular-nums">{i.project_roles.length}</TD>
                  <TD className="text-muted">
                    {formatDate(i.expires_at, me?.user.timezone)}
                  </TD>
                  <TD className="text-right">
                    <div className="flex justify-end gap-2">
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() => setEditingInvite(i)}
                      >
                        Edit
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        className="text-danger"
                        onClick={() => revoke.mutate(i.id)}
                      >
                        Revoke
                      </Button>
                    </div>
                  </TD>
                </TR>
              ))}
            </tbody>
          </Table>
        ) : (
          <p className="text-sm text-muted">No pending invitations.</p>
        )}
      </section>

      <InviteModal open={inviteOpen} onOpenChange={setInviteOpen} />
      <InviteModal
        open={!!editingInvite}
        invite={editingInvite}
        onOpenChange={(o) => {
          if (!o) setEditingInvite(null);
        }}
      />
    </div>
  );
}
