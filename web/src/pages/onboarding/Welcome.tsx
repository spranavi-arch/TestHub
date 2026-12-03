import { useMutation, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { useEffect, useState } from "react";
import { Navigate, useNavigate } from "react-router";

import { api, errorText } from "../../api/client";
import { keys, useMe, useOnboarding } from "../../api/hooks";
import type { Onboarding, OnboardingAnswers } from "../../api/types";
import { Button } from "../../components/ui/Button";
import { FormError } from "../../components/ui/Field";
import { PageSpinner } from "../../components/ui/Spinner";
import { AuthLayout } from "../auth/AuthLayout";
import { AUTOMATION, TOOLS, TRACKERS } from "./options";

/** The optional "Tell us about your team" step after sign-up. Answers can be changed later from the same page. */
export function Welcome() {
  const { data: me } = useMe();
  const isAdmin = me?.user.is_admin ?? false;
  const { data, isPending } = useOnboarding(isAdmin);
  const [answers, setAnswers] = useState<OnboardingAnswers>({
    current_tool: null,
    automation: null,
    tracker: null,
  });
  const queryClient = useQueryClient();
  const navigate = useNavigate();

  useEffect(() => {
    if (data)
      setAnswers({
        current_tool: data.current_tool,
        automation: data.automation,
        tracker: data.tracker,
      });
  }, [data]);

  const save = useMutation({
    mutationFn: (body: Partial<Onboarding>) =>
      api<Onboarding>("/org/onboarding", { method: "PATCH", body }),
    onSuccess: (state) => {
      queryClient.setQueryData(keys.onboarding, state);
      navigate("/projects", { replace: true });
    },
  });

  if (!me) return null;
  if (!isAdmin) return <Navigate to="/projects" replace />;
  if (isPending) return <PageSpinner />;

  const picked = Object.fromEntries(
    Object.entries(answers).filter(([, v]) => v !== null),
  );

  return (
    <AuthLayout
      title="Tell us about your team"
      subtitle="Three quick questions so we can suggest the right first steps. You can skip them."
    >
      <div className="space-y-6">
        <FormError message={save.error ? errorText(save.error) : null} />
        <Question
          legend="Where do you keep test cases today?"
          options={TOOLS}
          value={answers.current_tool}
          onChange={(v) => setAnswers((a) => ({ ...a, current_tool: v }))}
        />
        <Question
          legend="Which test automation framework do you use?"
          options={AUTOMATION}
          value={answers.automation}
          onChange={(v) => setAnswers((a) => ({ ...a, automation: v }))}
        />
        <Question
          legend="Which issue tracker do you use?"
          options={TRACKERS}
          value={answers.tracker}
          onChange={(v) => setAnswers((a) => ({ ...a, tracker: v }))}
        />
        <div className="flex items-center justify-between gap-3 pt-2">
          <Button
            variant="ghost"
            disabled={save.isPending}
            onClick={() => save.mutate({ answered: true })}
          >
            Skip for now
          </Button>
          <Button loading={save.isPending} onClick={() => save.mutate(picked)}>
            Continue
          </Button>
        </div>
      </div>
    </AuthLayout>
  );
}

function Question<T extends string>({
  legend,
  options,
  value,
  onChange,
}: {
  legend: string;
  options: { value: T; label: string }[];
  value: T | null;
  onChange: (v: T) => void;
}) {
  return (
    <fieldset>
      <legend className="mb-2 text-sm font-medium">{legend}</legend>
      <div className="flex flex-wrap gap-2" role="radiogroup">
        {options.map((o) => (
          <button
            key={o.value}
            type="button"
            role="radio"
            aria-checked={value === o.value}
            onClick={() => onChange(o.value)}
            className={clsx(
              "rounded-full border px-3 py-1.5 text-sm",
              value === o.value
                ? "border-brand bg-brand-soft font-medium text-fg"
                : "border-border text-muted hover:border-brand hover:text-fg",
            )}
          >
            {o.label}
          </button>
        ))}
      </div>
    </fieldset>
  );
}
