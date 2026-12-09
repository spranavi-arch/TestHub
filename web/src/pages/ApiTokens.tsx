import { useMutation, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { Bot, Check, Copy, KeyRound } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";

import { api, errorText } from "../api/client";
import { keys, useMe, useTokenPolicy, useTokens } from "../api/hooks";
import type {
  ApiTokenCreated,
  ApiTokenInfo,
  TokenPolicy,
  TokenScope,
} from "../api/types";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Field, FormError } from "../components/ui/Field";
import { Input, Select } from "../components/ui/Input";
import { Modal } from "../components/ui/Modal";
import { Table, TD, TH, THead, TR } from "../components/ui/Table";
import { useToast } from "../components/ui/Toast";
import { formatDate, timeAgo } from "../lib/format";

/** Profile › API tokens: personal tokens for scripts and for Claude (MCP). */
export function ApiTokens() {
  const { data: tokens } = useTokens();
  const { data: policy } = useTokenPolicy();
  const { data: me } = useMe();
  const [creating, setCreating] = useState<"plain" | "claude" | null>(null);
  const [revoking, setRevoking] = useState<ApiTokenInfo | null>(null);
  const queryClient = useQueryClient();
  const toast = useToast();
  const revoke = useMutation({
    mutationFn: (id: string) => api(`/me/tokens/${id}`, { method: "DELETE" }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: keys.tokens });
      toast(`Token "${revoking?.name}" revoked`);
      setRevoking(null);
    },
    onError: (e) => toast(errorText(e), "error"),
  });
  const tz = me?.user.timezone;

  return (
    <div className="space-y-4">
      <p className="text-sm text-muted">
        A token lets a script or Claude use TestHub as you. It can do only what
        your role allows, and a read-only token can only read. See the{" "}
        <a
          href="/api/docs"
          target="_blank"
          rel="noreferrer"
          className="font-medium text-brand hover:underline"
        >
          API documentation
        </a>
        .
      </p>
      {tokens && tokens.length > 0 ? (
        <Table>
          <THead>
            <tr>
              <TH>Name</TH>
              <TH>Access</TH>
              <TH>Last used</TH>
              <TH>Expires</TH>
              <TH className="w-24" />
            </tr>
          </THead>
          <tbody>
            {tokens.map((t) => (
              <TR key={t.id}>
                <TD>
                  <p className="font-medium">{t.name}</p>
                  <p className="font-mono text-xs text-muted">{t.prefix}…</p>
                </TD>
                <TD>
                  <Badge tone={t.scope === "write" ? "brand" : "neutral"}>
                    {t.scope === "write" ? "Read and write" : "Read only"}
                  </Badge>
                </TD>
                <TD className="text-sm text-muted">
                  {t.last_used_at ? timeAgo(t.last_used_at) : "Never"}
                </TD>
                <TD className="text-sm">
                  {t.status === "active" ? (
                    formatDate(t.expires_at, tz)
                  ) : (
                    <Badge tone="danger">
                      {t.status === "revoked" ? "Revoked" : "Expired"}
                    </Badge>
                  )}
                </TD>
                <TD className="text-right">
                  {t.status === "active" && (
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={() => setRevoking(t)}
                    >
                      Revoke
                    </Button>
                  )}
                </TD>
              </TR>
            ))}
          </tbody>
        </Table>
      ) : (
        <p className="text-sm text-muted">You have no API tokens.</p>
      )}
      {policy && !policy.api_tokens_enabled ? (
        <p className="rounded-md border border-border bg-surface-2 px-3 py-2 text-sm">
          Your organisation has turned API tokens off, so tokens don't work and
          you can't create one. Ask an administrator if you need one.
        </p>
      ) : (
        <>
          <div className="flex flex-wrap gap-2">
            {policy?.mcp_enabled !== false && (
              <Button onClick={() => setCreating("claude")}>
                <Bot className="size-4" /> Connect Claude
              </Button>
            )}
            <Button variant="secondary" onClick={() => setCreating("plain")}>
              <KeyRound className="size-4" /> New token
            </Button>
          </div>
          {policy && (!policy.mcp_enabled || policy.tokens_read_only) && (
            <p className="text-xs text-muted">
              {!policy.mcp_enabled &&
                "Your organisation has turned Claude access off. "}
              {policy.tokens_read_only &&
                "Your organisation allows read-only tokens only."}
            </p>
          )}
        </>
      )}

      <NewTokenModal
        open={!!creating}
        forClaude={creating === "claude"}
        policy={policy}
        onOpenChange={(o) => !o && setCreating(null)}
      />
      <Modal
        open={!!revoking}
        onOpenChange={(o) => !o && setRevoking(null)}
        title={`Revoke "${revoking?.name}"?`}
        description="Anything using this token stops working straight away. This can't be undone."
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

/** The MCP server's address as seen from this browser (works behind any proxy or domain). */
export const mcpUrl = () => `${window.location.origin}/api/mcp`;

export function claudeCommand(token: string) {
  return `claude mcp add --transport http testhub ${mcpUrl()} --header "Authorization: Bearer ${token}"`;
}

export function teamMcpJson() {
  return JSON.stringify(
    {
      mcpServers: {
        testhub: {
          type: "http",
          url: mcpUrl(),
          headers: { Authorization: "Bearer ${TESTHUB_TOKEN}" },
        },
      },
    },
    null,
    2,
  );
}

export function CopyBlock({ label, text }: { label: string; text: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="rounded-md border border-border bg-surface-2">
      <div className="flex items-center justify-between border-b border-border px-3 py-1.5">
        <span className="text-xs font-medium text-muted">{label}</span>
        <button
          type="button"
          className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-xs text-muted hover:bg-surface hover:text-fg"
          aria-label={`Copy ${label}`}
          onClick={() =>
            void navigator.clipboard.writeText(text).then(() => setCopied(true))
          }
        >
          {copied ? (
            <Check className="size-3.5" />
          ) : (
            <Copy className="size-3.5" />
          )}
          {copied ? "Copied" : "Copy"}
        </button>
      </div>
      <pre className="overflow-x-auto px-3 py-2 font-mono text-xs break-all whitespace-pre-wrap">
        {text}
      </pre>
    </div>
  );
}

function ClaudeSetup({ token }: { token: string }) {
  const [tab, setTab] = useState<"me" | "team">("me");
  return (
    <div className="space-y-3">
      <div role="tablist" className="flex gap-1 border-b border-border">
        {(
          [
            ["me", "Just me"],
            ["team", "Team repo (.mcp.json)"],
          ] as const
        ).map(([id, label]) => (
          <button
            key={id}
            type="button"
            role="tab"
            aria-selected={tab === id}
            onClick={() => setTab(id)}
            className={clsx(
              "-mb-px border-b-2 px-3 py-1.5 text-sm",
              tab === id
                ? "border-brand font-medium text-fg"
                : "border-transparent text-muted hover:text-fg",
            )}
          >
            {label}
          </button>
        ))}
      </div>
      {tab === "me" ? (
        <div className="space-y-3 text-sm">
          <p>
            Run this once in a terminal on the computer where you use Claude
            Code:
          </p>
          <CopyBlock label="Command" text={claudeCommand(token)} />
          <p className="text-muted">
            Then run <code className="font-mono text-xs">claude mcp list</code>{" "}
            and look for{" "}
            <span className="font-medium">testhub … ✓ Connected</span>. Ask
            Claude things like “what failed in the last run?”.
          </p>
        </div>
      ) : (
        <div className="space-y-3 text-sm">
          <p>
            Commit this file as{" "}
            <code className="font-mono text-xs">.mcp.json</code> at the top of
            your team&apos;s repository. It holds no secret: each person uses
            their own token.
          </p>
          <CopyBlock label=".mcp.json" text={teamMcpJson()} />
          <p>Then each person saves their token once:</p>
          <CopyBlock
            label="Windows (PowerShell or Command Prompt)"
            text={`setx TESTHUB_TOKEN "${token}"`}
          />
          <CopyBlock
            label="macOS or Linux (add to ~/.zshrc or ~/.bashrc)"
            text={`export TESTHUB_TOKEN="${token}"`}
          />
          <p className="text-muted">
            Open a new terminal afterwards, start Claude Code in the repository
            and approve the testhub server when asked.
          </p>
        </div>
      )}
    </div>
  );
}

const TOKEN_DAYS = [
  { days: 30, label: "30 days" },
  { days: 90, label: "90 days" },
  { days: 365, label: "1 year" },
];

function NewTokenModal({
  open,
  onOpenChange,
  forClaude = false,
  policy,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  forClaude?: boolean;
  policy?: TokenPolicy;
}) {
  const readOnly = policy?.tokens_read_only ?? false;
  const maxDays = policy?.max_token_days ?? 365;
  const [name, setName] = useState("");
  const [scope, setScope] = useState<TokenScope>("read");
  const [days, setDays] = useState(90);
  // Connect Claude starts with sensible values; the person can still change them.
  useEffect(() => {
    if (open && forClaude) {
      setName("Claude Code");
      setScope(readOnly ? "read" : "write");
    }
    if (open) setDays(Math.min(90, maxDays));
  }, [open, forClaude, readOnly, maxDays]);
  const [created, setCreated] = useState<ApiTokenCreated | null>(null);
  const [copied, setCopied] = useState(false);
  const queryClient = useQueryClient();
  const create = useMutation({
    mutationFn: () =>
      api<ApiTokenCreated>("/me/tokens", {
        method: "POST",
        body: { name: name.trim(), scope, expires_in_days: days },
      }),
    onSuccess: (t) => {
      setCreated(t);
      queryClient.invalidateQueries({ queryKey: keys.tokens });
    },
  });

  const close = (o: boolean) => {
    if (!o) {
      setName("");
      setScope("read");
      setDays(90);
      setCreated(null);
      setCopied(false);
      create.reset();
    }
    onOpenChange(o);
  };

  async function copy() {
    if (!created) return;
    await navigator.clipboard.writeText(created.token);
    setCopied(true);
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    if (name.trim()) create.mutate();
  }

  return (
    <Modal
      open={open}
      onOpenChange={close}
      wide={forClaude && !!created}
      title={
        forClaude
          ? created
            ? "Add TestHub to Claude Code"
            : "Connect Claude"
          : created
            ? "Copy your new token"
            : "New API token"
      }
      description={
        created
          ? "You won't see this token again. Copy what you need now; if you lose it, make a new one."
          : forClaude
            ? "Makes a token for Claude Code and shows the command that connects it. Claude can do only what your role allows."
            : "Give it a name you'll recognise, like the laptop or tool that uses it."
      }
      footer={
        created ? (
          <Button onClick={() => close(false)}>Done</Button>
        ) : (
          <>
            <Button variant="secondary" onClick={() => close(false)}>
              Cancel
            </Button>
            <Button
              type="submit"
              form="new-token"
              loading={create.isPending}
              disabled={!name.trim()}
            >
              {forClaude ? "Create token and show setup" : "Create token"}
            </Button>
          </>
        )
      }
    >
      {created && forClaude ? (
        <ClaudeSetup token={created.token} />
      ) : created ? (
        <div className="space-y-3">
          <div className="flex items-center gap-2">
            <Input
              readOnly
              aria-label="New token"
              value={created.token}
              className="font-mono text-xs"
              onFocus={(e) => e.target.select()}
            />
            <Button variant="secondary" onClick={() => void copy()}>
              {copied ? (
                <Check className="size-4" />
              ) : (
                <Copy className="size-4" />
              )}
              {copied ? "Copied" : "Copy"}
            </Button>
          </div>
          <p className="text-xs text-muted">
            {created.scope === "write" ? "Read and write" : "Read only"},
            expires in {days} days.
          </p>
        </div>
      ) : (
        <form id="new-token" onSubmit={submit} className="space-y-4">
          <Field label="Name" htmlFor="token-name">
            <Input
              id="token-name"
              autoFocus
              maxLength={100}
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Claude on my laptop"
            />
          </Field>
          <Field label="Access" htmlFor="token-scope">
            <Select
              id="token-scope"
              value={scope}
              onChange={(e) => setScope(e.target.value as TokenScope)}
            >
              <option value="read">Read only</option>
              {!readOnly && <option value="write">Read and write</option>}
            </Select>
          </Field>
          <Field label="Expires after" htmlFor="token-days">
            <Select
              id="token-days"
              value={days}
              onChange={(e) => setDays(Number(e.target.value))}
            >
              {TOKEN_DAYS.filter((o) => o.days <= maxDays).map((o) => (
                <option key={o.days} value={o.days}>
                  {o.label}
                </option>
              ))}
            </Select>
          </Field>
          <FormError message={create.error ? errorText(create.error) : null} />
        </form>
      )}
    </Modal>
  );
}
