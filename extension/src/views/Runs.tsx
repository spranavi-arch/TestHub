import { Lock } from "lucide-react";
import type { ReactNode } from "react";

import type { Session } from "../App";
import { api } from "../lib/api";
import type { Project, Run } from "../lib/types";
import { ErrorBox, Spinner, useLoad } from "../ui";

/** The project's runs: open ones first, with progress; locked runs at the end. */
export function Runs({
  session,
  project,
  onOpen,
  newRunButton,
}: {
  session: Session;
  project: Project;
  onOpen: (runId: string) => void;
  newRunButton: ReactNode;
}) {
  const runs = useLoad(() => api<Run[]>(`/projects/${project.id}/runs`), [project.id]);
  const color = new Map(session.statuses.map((s) => [s.id, s.color]));

  return (
    <div className="space-y-2 p-3">
      <div className="flex items-center justify-between">
        <h2 className="text-sm font-semibold">Test runs</h2>
        {newRunButton}
      </div>
      {runs.loading && !runs.data ? (
        <Spinner />
      ) : runs.error ? (
        <ErrorBox message={session.handle(runs.error)} />
      ) : runs.data!.length === 0 ? (
        <p className="py-6 text-center text-sm text-muted">No runs in {project.name} yet.</p>
      ) : (
        <ul className="space-y-2">
          {runs.data!.map((run) => (
            <li key={run.id}>
              <button
                type="button"
                onClick={() => onOpen(run.id)}
                className="w-full rounded-lg border border-border bg-surface p-2.5 text-left hover:border-brand"
              >
                <div className="flex items-center gap-1.5">
                  <span className="font-mono text-xs text-muted">{run.key}</span>
                  <span className="truncate font-medium">{run.name}</span>
                  {run.is_locked && <Lock className="ml-auto size-3.5 shrink-0 text-muted" aria-label="Locked" />}
                </div>
                <div className="mt-2 flex h-1.5 overflow-hidden rounded-full bg-surface-2" aria-hidden>
                  {run.counts
                    .filter((c) => c.count > 0)
                    .map((c) => (
                      <span
                        key={c.status_id}
                        style={{ width: `${(100 * c.count) / Math.max(run.total, 1)}%`, background: color.get(c.status_id) }}
                      />
                    ))}
                </div>
                <p className="mt-1 text-xs text-muted">
                  {run.completed} of {run.total} done · {run.percent_complete}%
                </p>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
