import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type FormEvent } from "react";

import { api, errorText } from "../../api/client";
import { keys, useOrgSettings } from "../../api/hooks";
import type { OrgSettings, TokenDays, TokenPolicy } from "../../api/types";
import { Button } from "../../components/ui/Button";
import { Field, FormError } from "../../components/ui/Field";
import { Checkbox, Input, Select } from "../../components/ui/Input";
import { PageSpinner } from "../../components/ui/Spinner";
import { useToast } from "../../components/ui/Toast";
import { PageHeader } from "../PageHeader";

export function AdminSettings() {
  const { data, isPending } = useOrgSettings();
  const [estimate, setEstimate] = useState("");
  const [autoIssue, setAutoIssue] = useState(false);
  const [policy, setPolicy] = useState<TokenPolicy>({
    api_tokens_enabled: true,
    mcp_enabled: true,
    tokens_read_only: false,
    max_token_days: 365,
    extension_enabled: true,
  });
  const queryClient = useQueryClient();
  const toast = useToast();

  useEffect(() => {
    if (data) {
      setEstimate(data.default_estimate_minutes?.toString() ?? "");
      setAutoIssue(data.auto_issue_on_failed);
      setPolicy({
        api_tokens_enabled: data.api_tokens_enabled,
        mcp_enabled: data.mcp_enabled,
        tokens_read_only: data.tokens_read_only,
        max_token_days: data.max_token_days,
        extension_enabled: data.extension_enabled,
      });
    }
  }, [data]);

  const save = useMutation({
    mutationFn: () =>
      api<OrgSettings>("/admin/settings", {
        method: "PATCH",
        body: {
          default_estimate_minutes: estimate === "" ? null : Number(estimate),
          auto_issue_on_failed: autoIssue,
          ...policy,
        },
      }),
    onSuccess: (s) => {
      queryClient.setQueryData(keys.orgSettings, s);
      queryClient.invalidateQueries({ queryKey: keys.tokenPolicy });
      toast("Settings saved");
    },
  });

  if (isPending) return <PageSpinner />;

  function submit(e: FormEvent) {
    e.preventDefault();
    save.mutate();
  }

  return (
    <div className="max-w-xl">
      <PageHeader title="Settings" subtitle="Organization-wide defaults." />
      <form
        onSubmit={submit}
        className="space-y-4 rounded-lg border border-border bg-surface p-5"
      >
        <FormError message={save.error ? errorText(save.error) : null} />
        <Field
          label="Default estimate (minutes)"
          htmlFor="default-estimate"
          hint="Used when a test case is saved without an estimate. Estimates feed the run workload charts. Leave empty for none."
        >
          <Input
            id="default-estimate"
            type="number"
            min={0}
            max={100000}
            className="w-40"
            value={estimate}
            onChange={(e) => setEstimate(e.target.value)}
          />
        </Field>
        <div>
          <label className="flex items-start gap-2 text-sm">
            <Checkbox
              id="auto-issue"
              className="mt-0.5"
              checked={autoIssue}
              onChange={(e) => setAutoIssue(e.target.checked)}
            />
            <span>
              <span className="font-medium">
                Create an issue for every Failed result
              </span>
              <span className="block text-xs text-muted">
                Each failure gets its own new issue, reported by the tester and
                linked to the result. Off by default: testers can always use
                “Add issue” on a result instead.
              </span>
            </span>
          </label>
        </div>
        <fieldset className="space-y-3 border-t border-border pt-4">
          <legend className="float-left w-full text-sm font-semibold">
            API tokens and Claude
          </legend>
          <p className="clear-left text-xs text-muted">
            People create personal API tokens in Profile to use the API or to
            connect Claude. Admin › API tokens lists them all.
          </p>
          <Toggle
            id="tokens-enabled"
            checked={policy.api_tokens_enabled}
            onChange={(v) => setPolicy({ ...policy, api_tokens_enabled: v })}
            title="Allow API tokens"
            text="Off: every token stops working at once and nobody can create one. Turning it back on revives tokens that haven't expired."
          />
          <Toggle
            id="mcp-enabled"
            checked={policy.mcp_enabled}
            disabled={!policy.api_tokens_enabled}
            onChange={(v) => setPolicy({ ...policy, mcp_enabled: v })}
            title="Allow Claude (MCP)"
            text="Off: Claude can't connect, while tokens still work for scripts and the API."
          />
          <Toggle
            id="tokens-read-only"
            checked={policy.tokens_read_only}
            disabled={!policy.api_tokens_enabled}
            onChange={(v) => setPolicy({ ...policy, tokens_read_only: v })}
            title="Read-only tokens only"
            text="Tokens, and Claude, can look but not change anything. Existing read-and-write tokens act as read-only."
          />
          <Field
            label="Longest token lifetime"
            htmlFor="max-token-days"
            hint="Tokens older than this stop working, including ones made before you changed it."
          >
            <Select
              id="max-token-days"
              className="w-40"
              disabled={!policy.api_tokens_enabled}
              value={policy.max_token_days}
              onChange={(e) =>
                setPolicy({
                  ...policy,
                  max_token_days: Number(e.target.value) as TokenDays,
                })
              }
            >
              <option value={30}>30 days</option>
              <option value={90}>90 days</option>
              <option value={365}>1 year</option>
            </Select>
          </Field>
        </fieldset>
        <fieldset className="space-y-3 border-t border-border pt-4">
          <legend className="float-left w-full text-sm font-semibold">
            Browser extension
          </legend>
          <p className="clear-left text-xs text-muted">
            Testers record results and screenshots from a Chrome or Edge side
            panel. It signs in as each person and appears under Connected apps.
            The token and Claude settings above don&apos;t affect it.
          </p>
          <Toggle
            id="extension-enabled"
            checked={policy.extension_enabled}
            onChange={(v) => setPolicy({ ...policy, extension_enabled: v })}
            title="Allow the browser extension"
            text="Off: the extension stops working at once and nobody can sign in to it."
          />
        </fieldset>
        <div className="flex justify-end">
          <Button type="submit" loading={save.isPending}>
            Save
          </Button>
        </div>
      </form>
    </div>
  );
}

function Toggle({
  id,
  checked,
  disabled,
  onChange,
  title,
  text,
}: {
  id: string;
  checked: boolean;
  disabled?: boolean;
  onChange: (value: boolean) => void;
  title: string;
  text: string;
}) {
  return (
    <label
      htmlFor={id}
      className={`flex items-start gap-2 text-sm ${disabled ? "opacity-50" : ""}`}
    >
      <Checkbox
        id={id}
        className="mt-0.5"
        checked={checked}
        disabled={disabled}
        onChange={(e) => onChange(e.target.checked)}
      />
      <span>
        <span className="font-medium">{title}</span>
        <span className="block text-xs text-muted">{text}</span>
      </span>
    </label>
  );
}
