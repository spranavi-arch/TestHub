import { Lock, Paperclip, UserRound, X } from "lucide-react";

import type { Session } from "../App";
import { api } from "../lib/api";
import type { Project, RunCase, RunCaseDetail } from "../lib/types";
import { Button, ErrorBox, Note, Spinner, useLoad } from "../ui";
import { ResultForm } from "./ResultForm";

/** One case, as on the web case panel: add a result (if it's yours, or you can edit runs), then the
 * steps and every earlier result. Over the run list. */
export function CaseDetail({
  session,
  project,
  runCase,
  locked,
  mayRecord,
  webLink,
  onChanged,
  onClose,
}: {
  session: Session;
  project: Project;
  runCase: RunCase;
  locked: boolean;
  mayRecord: boolean;
  webLink: string;
  onChanged: () => void;
  onClose: () => void;
}) {
  const detail = useLoad(() => api<RunCaseDetail>(`/run-cases/${runCase.id}`), [runCase.id]);
  const status = new Map(session.statuses.map((s) => [s.id, s]));
  const d = detail.data;

  return (
    <div role="dialog" aria-label={runCase.key} className="fixed inset-0 z-10 flex flex-col bg-bg">
      <div className="flex items-start gap-2 border-b border-border bg-surface px-3 py-2">
        <div className="min-w-0 flex-1">
          <p className="font-mono text-xs text-muted">{runCase.key}</p>
          <h2 className="font-semibold">{runCase.title}</h2>
          <p className="text-xs text-muted">
            {runCase.suite_name} › {runCase.section_name}
            {runCase.assignee_name && ` · ${runCase.assignee_name}`}
          </p>
        </div>
        <Button variant="ghost" size="sm" onClick={onClose} aria-label="Close">
          <X className="size-4" />
        </Button>
      </div>
      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-3">
        {detail.loading && !d ? (
          <Spinner />
        ) : detail.error ? (
          <ErrorBox message={session.handle(detail.error)} />
        ) : (
          <>
            {locked ? (
              <Note>
                <Lock className="mr-1 inline size-3.5" />
                This run is locked, so results can't be added.
              </Note>
            ) : mayRecord ? (
              <ResultForm
                session={session}
                project={project}
                runCase={runCase}
                webLink={webLink}
                onSaved={() => {
                  detail.reload();
                  onChanged();
                }}
              />
            ) : (
              <Note>
                <UserRound className="mr-1 inline size-3.5" />
                {runCase.assignee_name
                  ? `Assigned to ${runCase.assignee_name}. Only they or a Lead can record results.`
                  : "Not assigned yet. Ask a Lead to assign it to you to record results."}
              </Note>
            )}
            {d!.preconditions && (
              <section>
                <h3 className="mb-1 text-xs font-semibold text-muted uppercase">Preconditions</h3>
                <div className="rich" dangerouslySetInnerHTML={{ __html: d!.preconditions }} />
              </section>
            )}
            <section>
              <h3 className="mb-1 text-xs font-semibold text-muted uppercase">Steps</h3>
              {d!.steps.length === 0 ? (
                <p className="text-muted">No steps.</p>
              ) : (
                <ol className="space-y-2">
                  {d!.steps.map((step, i) => (
                    <li key={i} className="rounded-md border border-border bg-surface p-2">
                      <div className="flex gap-2">
                        <span className="text-xs font-semibold text-muted">{i + 1}</span>
                        <div className="rich min-w-0 flex-1" dangerouslySetInnerHTML={{ __html: step.instruction }} />
                      </div>
                      {step.expected && (
                        <div className="mt-1 ml-5 border-t border-border pt-1">
                          <span className="text-xs font-medium text-muted">Expected: </span>
                          <div className="rich inline" dangerouslySetInnerHTML={{ __html: step.expected }} />
                        </div>
                      )}
                    </li>
                  ))}
                </ol>
              )}
            </section>
            <section>
              <h3 className="mb-1 text-xs font-semibold text-muted uppercase">Results</h3>
              {d!.results.length === 0 ? (
                <p className="text-muted">No results yet.</p>
              ) : (
                <ul className="space-y-2">
                  {d!.results.map((r) => {
                    const s = status.get(r.status_id);
                    return (
                      <li key={r.id} className="rounded-md border border-border bg-surface p-2">
                        <div className="flex items-center gap-1.5 text-xs">
                          <span className="rounded px-1.5 py-0.5 font-medium text-white" style={{ background: s?.color }}>
                            {s?.name ?? "Status"}
                          </span>
                          <span className="text-muted">
                            {r.created_by_name} · {new Date(r.created_at).toLocaleString()}
                          </span>
                        </div>
                        {r.comment && <div className="rich mt-1" dangerouslySetInnerHTML={{ __html: r.comment }} />}
                        {r.files.length > 0 && (
                          <p className="mt-1 flex items-center gap-1 text-xs text-muted">
                            <Paperclip className="size-3" /> {r.files.map((f) => f.filename).join(", ")}
                          </p>
                        )}
                      </li>
                    );
                  })}
                </ul>
              )}
            </section>
          </>
        )}
      </div>
    </div>
  );
}
