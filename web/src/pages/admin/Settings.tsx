import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type FormEvent } from "react";

import { api, errorText } from "../../api/client";
import { keys, useOrgSettings } from "../../api/hooks";
import type { OrgSettings } from "../../api/types";
import { Button } from "../../components/ui/Button";
import { Field, FormError } from "../../components/ui/Field";
import { Checkbox, Input } from "../../components/ui/Input";
import { PageSpinner } from "../../components/ui/Spinner";
import { useToast } from "../../components/ui/Toast";
import { PageHeader } from "../PageHeader";

export function AdminSettings() {
  const { data, isPending } = useOrgSettings();
  const [estimate, setEstimate] = useState("");
  const [autoIssue, setAutoIssue] = useState(false);
  const queryClient = useQueryClient();
  const toast = useToast();

  useEffect(() => {
    if (data) {
      setEstimate(data.default_estimate_minutes?.toString() ?? "");
      setAutoIssue(data.auto_issue_on_failed);
    }
  }, [data]);

  const save = useMutation({
    mutationFn: () =>
      api<OrgSettings>("/admin/settings", {
        method: "PATCH",
        body: {
          default_estimate_minutes: estimate === "" ? null : Number(estimate),
          auto_issue_on_failed: autoIssue,
        },
      }),
    onSuccess: (s) => {
      queryClient.setQueryData(keys.orgSettings, s);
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
        <div className="flex justify-end">
          <Button type="submit" loading={save.isPending}>
            Save
          </Button>
        </div>
      </form>
    </div>
  );
}
