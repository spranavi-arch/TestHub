import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Download } from "lucide-react";
import { useState } from "react";

import { api, errorText } from "../api/client";
import { keys, useConnections, useMe, useTokenPolicy } from "../api/hooks";
import type { Connection } from "../api/types";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Modal } from "../components/ui/Modal";
import { Table, TD, TH, THead, TR } from "../components/ui/Table";
import { useToast } from "../components/ui/Toast";
import { formatDate, timeAgo } from "../lib/format";
import { CopyBlock, mcpUrl } from "./ApiTokens";

export const accessLabel = (scope: string) =>
  scope === "write" ? "Read and write" : "Read only";

/** Profile › Connected apps: Claude or ChatGPT on the web, acting as you (5B). */
export function ConnectedApps() {
  const { data: connections } = useConnections();
  const { data: policy } = useTokenPolicy();
  const { data: me } = useMe();
  const [ending, setEnding] = useState<Connection | null>(null);
  const queryClient = useQueryClient();
  const toast = useToast();
  const disconnect = useMutation({
    mutationFn: (id: string) =>
      api(`/me/connections/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: keys.connections });
      toast(`${ending?.app_name} disconnected`);
      setEnding(null);
    },
    onError: (e) => toast(errorText(e), "error"),
  });
  const off =
    policy && (!policy.api_tokens_enabled || !policy.mcp_enabled);

  return (
    <div className="space-y-4">
      <p className="text-sm text-muted">
        Claude or ChatGPT on the web, and the TestHub browser extension. Each
        one acts as you, with your role&apos;s permissions, until you
        disconnect it.
      </p>
      {connections && connections.length > 0 ? (
        <Table>
          <THead>
            <tr>
              <TH>App</TH>
              <TH>Access</TH>
              <TH>Connected</TH>
              <TH>Last used</TH>
              <TH className="w-28" />
            </tr>
          </THead>
          <tbody>
            {connections.map((c) => (
              <TR key={c.id}>
                <TD>
                  <p className="font-medium">{c.app_name}</p>
                  <p className="text-xs text-muted">{c.app_host}</p>
                </TD>
                <TD className="whitespace-nowrap">
                  <Badge tone={c.scope === "write" ? "brand" : "neutral"}>
                    {accessLabel(c.scope)}
                  </Badge>
                </TD>
                <TD className="text-sm whitespace-nowrap text-muted">
                  {formatDate(c.created_at, me?.user.timezone)}
                </TD>
                <TD className="text-sm whitespace-nowrap text-muted">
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
      ) : (
        <p className="text-sm text-muted">No apps are connected.</p>
      )}
      {off ? (
        <p className="rounded-md border border-border bg-surface-2 px-3 py-2 text-sm">
          Your organisation has turned{" "}
          {policy.api_tokens_enabled ? "Claude access" : "API tokens"} off, so
          connected apps don&apos;t work right now.
        </p>
      ) : (
        <details className="rounded-md border border-border px-3 py-2 text-sm">
          <summary className="cursor-pointer font-medium">
            How to connect Claude or ChatGPT on the web
          </summary>
          <div className="mt-3 space-y-3">
            <p>
              Your workspace administrator adds TestHub once, for everyone,
              with this address:
            </p>
            <CopyBlock label="TestHub MCP server" text={mcpUrl()} />
            <ul className="list-disc space-y-1 pl-5">
              <li>
                <span className="font-medium">Claude:</span> Organization
                settings › Connectors › Add custom connector, with this URL.
              </li>
              <li>
                <span className="font-medium">ChatGPT:</span> Workspace
                settings › Connectors › Create, with this URL and
                authentication “OAuth”.
              </li>
            </ul>
            <p className="text-muted">
              Then each person clicks Connect next to TestHub in Claude or
              ChatGPT, signs in here and chooses what it may do. It appears
              in this list.
            </p>
          </div>
        </details>
      )}
      <Modal
        open={!!ending}
        onOpenChange={(o) => !o && setEnding(null)}
        title={`Disconnect ${ending?.app_name}?`}
        description="It stops working with TestHub straight away. You can connect it again from the app."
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
    </div>
  );
}

/** Profile › Browser extension: download and install the Chrome/Edge side panel (5C). */
export function BrowserExtension() {
  const { data: policy } = useTokenPolicy();
  if (policy && !policy.extension_enabled) {
    return (
      <p className="rounded-md border border-border bg-surface-2 px-3 py-2 text-sm">
        Your organisation has turned the browser extension off.
      </p>
    );
  }
  return (
    <div className="space-y-3 text-sm">
      <p className="text-muted">
        Record results and screenshots from a side panel in Chrome or Edge,
        next to the app you are testing: open a run, click a case to record
        its result with a comment and pasted screenshots, or tick several
        cases to set their status at once.
      </p>
      <a
        href="/extension/testhub-extension.zip"
        download
        className="inline-flex h-9 items-center gap-2 rounded-md bg-brand px-3 font-medium text-on-brand hover:bg-brand-hover"
      >
        <Download className="size-4" /> Download the extension
      </a>
      <ol className="list-decimal space-y-1 pl-5">
        <li>Unzip the download into a folder you keep.</li>
        <li>
          Open{" "}
          <code className="font-mono text-xs">chrome://extensions</code> (or{" "}
          <code className="font-mono text-xs">edge://extensions</code>), turn
          on <span className="font-medium">Developer mode</span>, click{" "}
          <span className="font-medium">Load unpacked</span> and choose that
          folder.
        </li>
        <li>
          Click the TestHub icon in the toolbar (pin it from the puzzle-piece
          menu to keep it handy) and choose{" "}
          <span className="font-medium">Sign in</span>. It already knows this
          TestHub (
          <code className="font-mono text-xs">{window.location.origin}</code>
          ), so there is nothing to type.
        </li>
      </ol>
      <p className="text-muted">
        When a new version of the extension is announced, download it again,
        unzip it over the same folder and click the reload icon on the
        extension in <code className="font-mono text-xs">chrome://extensions</code>.
        You stay signed in.
      </p>
    </div>
  );
}
