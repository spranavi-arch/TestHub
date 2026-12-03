import { useMutation, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Circle, X } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router";

import { api } from "../../api/client";
import { keys, useOnboarding } from "../../api/hooks";
import type { ChecklistItem, Onboarding, Project } from "../../api/types";
import { checklistLabel } from "./options";

/** The admin's getting-started checklist. Items tick themselves off from real data. */
export function GettingStarted({
  projects,
  onCreateProject,
}: {
  projects: Project[];
  onCreateProject: () => void;
}) {
  const { data } = useOnboarding();
  const queryClient = useQueryClient();
  const dismiss = useMutation({
    mutationFn: () =>
      api<Onboarding>("/org/onboarding", {
        method: "PATCH",
        body: { dismissed: true },
      }),
    onSuccess: (s) => queryClient.setQueryData(keys.onboarding, s),
  });
  if (!data || data.dismissed) return null;

  const first = projects[0];
  const action = (item: ChecklistItem): ReactNode => {
    if (item.done || item.coming_soon) return null;
    const link = "text-xs font-medium text-brand hover:underline";
    switch (item.key) {
      case "create_project":
        return (
          <button type="button" className={link} onClick={onCreateProject}>
            New project
          </button>
        );
      case "invite_team":
        return (
          <Link to="/admin/users" className={link}>
            Invite people
          </Link>
        );
      case "import_cases":
        return first ? (
          <Link to={`/projects/${first.id}/cases`} className={link}>
            Open test cases
          </Link>
        ) : null;
      case "first_run":
        return first ? (
          <Link to={`/projects/${first.id}/runs`} className={link}>
            Open test runs
          </Link>
        ) : null;
      default:
        return null;
    }
  };
  const done = data.checklist.filter((i) => i.done).length;

  return (
    <section
      aria-label="Getting started"
      className="mb-6 rounded-lg border border-border bg-surface p-5"
    >
      <div className="flex items-start gap-3">
        <div className="mr-auto">
          <h2 className="font-semibold">Getting started</h2>
          <p className="text-xs text-muted">
            {done} of {data.checklist.length} done ·{" "}
            <Link to="/welcome" className="text-brand hover:underline">
              {data.answered
                ? "Change your answers"
                : "Tell us about your team"}
            </Link>
          </p>
        </div>
        <button
          type="button"
          aria-label="Dismiss getting started"
          title="Dismiss"
          className="rounded p-1 text-muted hover:bg-surface-2 hover:text-fg"
          onClick={() => dismiss.mutate()}
        >
          <X className="size-4" />
        </button>
      </div>
      <ul className="mt-3 grid gap-x-6 gap-y-2 sm:grid-cols-2">
        {data.checklist.map((item) => (
          <li key={item.key} className="flex items-center gap-2 text-sm">
            {item.done ? (
              <CheckCircle2
                className="size-4 shrink-0 text-brand"
                aria-label="Done"
              />
            ) : (
              <Circle
                className="size-4 shrink-0 text-muted"
                aria-label="Not done"
              />
            )}
            <span className={item.done ? "text-muted line-through" : ""}>
              {checklistLabel(item, data)}
            </span>
            {item.coming_soon && (
              <span className="rounded-full bg-surface-2 px-2 py-0.5 text-[11px] text-muted">
                Coming soon
              </span>
            )}
            <span className="ml-auto">{action(item)}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}
