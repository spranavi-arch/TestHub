import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";

import { api, errorText } from "../../api/client";
import {
  keys,
  useAdminConnections,
  useAdminTokens,
  useMe,
  useOrgSettings,
} from "../../api/hooks";
import type { AdminApiToken, AdminConnection } from "../../api/types";
import { Badge } from "../../components/ui/Badge";
import { Button } from "../../components/ui/Button";
import { FormError } from "../../components/ui/Field";
import { Modal } from "../../components/ui/Modal";
import { PageSpinner } from "../../components/ui/Spinner";
import { Table, TD, TH, THead, TR } from "../../components/ui/Table";
import { useToast } from "../../components/ui/Toast";
import { formatDate, timeAgo } from "../../lib/format";
import { accessLabel } from "../ConnectedApps";
import { PageHeader } from "../PageHeader";

/** Admin › API tokens: everyone's active tokens, with revoke (5A). */
export function AdminApiTokens() {
  const { data: me } = useMe();
  const tokens = useAdminTokens();
  const { data: settings } = useOrgSettings();
  const [revoking, setRevoking] = useState<AdminApiToken | null>(null);
  const queryClient = useQueryClient();
  const toast = useToast();
  const revoke = useMutation({
    mutationFn: (id: string) =>
      api(`/admin/tokens/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: keys.adminTokens });
      queryClient.invalidateQueries({ queryKey: keys.tokens });
      toast(`Revoked ${revoking?.user_name}'s token "${revoking?.name}"`);
      setRevoking(null);
    },
    onError: (e) => toast(errorText(e), "error"),
  });
  const tz = me?.user.timezone;

  return (
    <div className="mx-auto max-w-5xl space-y-4">
      <PageHeader
        title="API tokens"
        subtitle="Everyone's active tokens and connected apps. Each one acts as its owner, with their permissions."
      />
      {settings && !settings.api_tokens_enabled && (
        <p className="rounded-md border border-border bg-surface-2 px-3 py-2 text-sm">
          API tokens are turned off, so none of these work right now. Change
          this in{" "}
          <Link
            to="/admin/settings"
            className="font-medium text-brand hover:underline"
          >
            Settings
          </Link>
          .
        </p>
      )}
      {tokens.isPending ? (
        <PageSpinner />
      ) : tokens.error ? (
        <FormError message={errorText(tokens.error)} />
      ) : tokens.data.length === 0 ? (
        <p className="text-sm text-muted">Nobody has an active API token.</p>
      ) : (
        <Table>
          <THead>
            <tr>
              <TH>Owner</TH>
              <TH>Token</TH>
              <TH>Access</TH>
              <TH>Created</TH>
              <TH>Last used</TH>
              <TH>Expires</TH>
              <TH className="w-24" />
            </tr>
          </THead>
          <tbody>
            {tokens.data.map((t) => (
              <TR key={t.id}>
                <TD>
                  <p className="font-medium">{t.user_name}</p>
                  <p className="text-xs text-muted">{t.user_email}</p>
                </TD>
                <TD>
                  <p>{t.name}</p>
                  <p className="font-mono text-xs text-muted">{t.prefix}…</p>
                </TD>
                <TD>
                  <Badge tone={t.scope === "write" ? "brand" : "neutral"}>
                    {t.scope === "write" ? "Read and write" : "Read only"}
                  </Badge>
                </TD>
                <TD className="text-sm text-muted">
                  {formatDate(t.created_at, tz)}
                </TD>
                <TD className="text-sm text-muted">
                  {t.last_used_at ? timeAgo(t.last_used_at) : "Never"}
                </TD>
                <TD className="text-sm">{formatDate(t.expires_at, tz)}</TD>
                <TD className="text-right">
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => setRevoking(t)}
                  >
                    Revoke
                  </Button>
                </TD>
              </TR>
            ))}
          </tbody>
        </Table>
      )}
      <AdminConnections tz={tz} />
      <Modal
        open={!!revoking}
        onOpenChange={(o) => !o && setRevoking(null)}
        title={`Revoke ${revoking?.user_name}'s token "${revoking?.name}"?`}
        description="Anything using this token, including Claude, stops working straight away. The owner can create a new one. This is recorded in the audit log."
        footer={
          <>
            <Button variant="secondary" onClick={() => setRevoking(null)}>
              Cancel
            </Button>
            <Button
              variant="danger"
              loading={revoke.isPending}
              onClick={() => revoking && revoke.mutate(revoking.id)}
            >
              Revoke token
            </Button>
          </>
        }
      >
        <span />
      </Modal>
    </div>
  );
}

/** Everyone's connected apps (Claude or ChatGPT on the web, 5B), with Disconnect. */
function AdminConnections({ tz }: { tz?: string }) {
  const connections = useAdminConnections();
  const [ending, setEnding] = useState<AdminConnection | null>(null);
  const queryClient = useQueryClient();
  const toast = useToast();
  const disconnect = useMutation({
    mutationFn: (id: string) =>
      api(`/admin/connections/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: keys.adminConnections });
      queryClient.invalidateQueries({ queryKey: keys.connections });
      toast(`Disconnected ${ending?.user_name}'s ${ending?.app_name}`);
      setEnding(null);
    },
    onError: (e) => toast(errorText(e), "error"),
  });

  return (
    <section className="space-y-3 pt-4">
      <div>
        <h2 className="text-base font-semibold">Connected apps</h2>
        <p className="text-sm text-muted">
          Claude or ChatGPT on the web, and the TestHub browser extension,
          connected by each person. They act as that person until
          disconnected.
        </p>
      </div>
      {connections.isPending ? (
        <PageSpinner />
      ) : connections.error ? (
        <FormError message={errorText(connections.error)} />
      ) : connections.data.length === 0 ? (
        <p className="text-sm text-muted">Nobody has connected an app.</p>
      ) : (
        <Table>
          <THead>
            <tr>
              <TH>Person</TH>
              <TH>App</TH>
              <TH>Access</TH>
              <TH>Connected</TH>
              <TH>Last used</TH>
              <TH className="w-28" />
            </tr>
          </THead>
          <tbody>
            {connections.data.map((c) => (
              <TR key={c.id}>
                <TD>
                  <p className="font-medium">{c.user_name}</p>
                  <p className="text-xs text-muted">{c.user_email}</p>
                </TD>
                <TD>
                  <p>{c.app_name}</p>
                  <p className="text-xs text-muted">{c.app_host}</p>
                </TD>
                <TD>
                  <Badge tone={c.scope === "write" ? "brand" : "neutral"}>
                    {accessLabel(c.scope)}
                  </Badge>
                </TD>
                <TD className="text-sm text-muted">
                  {formatDate(c.created_at, tz)}
                </TD>
                <TD className="text-sm text-muted">
                  {c.last_used_at ? timeAgo(c.last_used_at) : "Never"}
                </TD>
                <TD className="text-right">
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => setEnding(c)}
                  >
                    Disconnect
                  </Button>
                </TD>
              </TR>
            ))}
          </tbody>
        </Table>
      )}
      <Modal
        open={!!ending}
        onOpenChange={(o) => !o && setEnding(null)}
        title={`Disconnect ${ending?.user_name}'s ${ending?.app_name}?`}
        description="It stops working with TestHub straight away. The person can connect it again. This is recorded in the audit log."
        footer={
          <>
            <Button variant="secondary" onClick={() => setEnding(null)}>
              Cancel
            </Button>
            <Button
              variant="danger"
              loading={disconnect.isPending}
              onClick={() => ending && disconnect.mutate(ending.id)}
            >
              Disconnect
            </Button>
          </>
        }
      >
        <span />
      </Modal>
    </section>
  );
}
