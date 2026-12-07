import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";

import { api, errorText } from "../../api/client";
import { keys, useAdminTokens, useMe, useOrgSettings } from "../../api/hooks";
import type { AdminApiToken } from "../../api/types";
import { Badge } from "../../components/ui/Badge";
import { Button } from "../../components/ui/Button";
import { FormError } from "../../components/ui/Field";
import { Modal } from "../../components/ui/Modal";
import { PageSpinner } from "../../components/ui/Spinner";
import { Table, TD, TH, THead, TR } from "../../components/ui/Table";
import { useToast } from "../../components/ui/Toast";
import { formatDate, timeAgo } from "../../lib/format";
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
        subtitle="Everyone's active tokens. Each one acts as its owner, with their permissions; Claude connects with one too."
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
