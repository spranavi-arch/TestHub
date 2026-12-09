import { useState } from "react";

import type { Session } from "../App";
import { api } from "../lib/api";
import type { Project, RunCase } from "../lib/types";
import { Button, ErrorBox, inputClass, useLoad } from "../ui";

interface Assignee {
  user_id: string;
  name: string;
}

/** Ticked cases, as on the web run page: set one status for all of them, and (Test Run › Edit)
 * assign them. A comment and screenshots go on one case: open it. */
export function BulkBar({
  session,
  project,
  runId,
  cases,
  canAssign,
  onClear,
  onChanged,
}: {
  session: Session;
  project: Project;
  runId: string;
  cases: RunCase[];
  canAssign: boolean;
  onClear: () => void;
  onChanged: (clear: boolean) => void;
}) {
  const [statusId, setStatusId] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const n = cases.length;
  const what = n === 1 ? cases[0].key : `${n} cases`;

  async function setStatus() {
    setBusy(true);
    setError(null);
    try {
      await api(`/runs/${runId}/results/bulk`, { method: "POST", body: { run_case_ids: cases.map((c) => c.id), status_id: statusId } });
      setStatusId("");
      onChanged(true);
    } catch (e) {
      setError(session.handle(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-label="Selected cases" className="space-y-2 border-t-2 border-brand bg-surface px-3 py-2 shadow-lg">
      <div className="flex items-center justify-between">
        <span className="text-sm font-semibold">{n === 1 ? "1 case selected" : `${n} cases selected`}</span>
        <Button variant="ghost" size="sm" onClick={onClear}>
          Clear
        </Button>
      </div>
      <div className="flex gap-1.5">
        <select aria-label="Set result" className={inputClass + " h-8 flex-1 py-0"} value={statusId} onChange={(e) => setStatusId(e.target.value)}>
          <option value="">Set result…</option>
          {session.statuses
            .filter((s) => s.system_key !== "untested")
            .map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
        </select>
        <Button size="sm" disabled={!statusId} loading={busy} onClick={() => void setStatus()}>
          Apply
        </Button>
      </div>
      {canAssign && (
        <AssignTo
          session={session}
          project={project}
          runId={runId}
          cases={cases}
          onAssigned={(who) => {
            setDone(`${what} assigned to ${who}.`);
            onChanged(false);
          }}
        />
      )}
      {done && <p className="text-xs text-muted" role="status">{done}</p>}
      {error && <ErrorBox message={error} />}
      <p className="text-xs text-muted">To add a comment or screenshots, open a case.</p>
    </section>
  );
}

/** Give the selected cases to someone (or nobody). Tick some for one person, then others for another. */
function AssignTo({
  session,
  project,
  runId,
  cases,
  onAssigned,
}: {
  session: Session;
  project: Project;
  runId: string;
  cases: RunCase[];
  onAssigned: (who: string) => void;
}) {
  const people = useLoad(() => api<Assignee[]>(`/projects/${project.id}/assignees`), [project.id]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const me = session.me.user.id;
  const sorted = [...(people.data ?? [])].sort((a, b) => (a.user_id === me ? -1 : b.user_id === me ? 1 : a.name.localeCompare(b.name)));

  async function assign(value: string) {
    if (!value) return;
    const assigneeId = value === "nobody" ? null : value;
    setBusy(true);
    setError(null);
    try {
      await api(`/runs/${runId}/assign`, { method: "POST", body: { run_case_ids: cases.map((c) => c.id), assignee_id: assigneeId } });
      onAssigned(assigneeId === null ? "nobody" : assigneeId === me ? "you" : (sorted.find((p) => p.user_id === assigneeId)?.name ?? "them"));
    } catch (e) {
      setError(session.handle(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <select
        aria-label="Assign to"
        className={inputClass + " h-8 py-0"}
        value=""
        disabled={busy || people.loading}
        onChange={(e) => void assign(e.target.value)}
      >
        <option value="">{busy ? "Assigning…" : "Assign to…"}</option>
        {sorted.map((p) => (
          <option key={p.user_id} value={p.user_id}>
            {p.user_id === me ? `${p.name} (you)` : p.name}
          </option>
        ))}
        <option value="nobody">Nobody (unassign)</option>
      </select>
      {error && <ErrorBox message={error} />}
    </>
  );
}
