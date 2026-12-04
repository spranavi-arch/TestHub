import { FolderKanban, Lock, Play, Plus, X } from "lucide-react";
import { useState, type ReactNode } from "react";
import { Link, useNavigate, useParams } from "react-router";

import { can } from "../../lib/perms";
import { useMe, useRuns, useStatusMap } from "../../api/hooks";
import type { ResultStatus, Run } from "../../api/types";
import { Button } from "../../components/ui/Button";
import { EmptyState } from "../../components/ui/EmptyState";
import { PageSpinner } from "../../components/ui/Spinner";
import { Table, TD, TH, THead, TR } from "../../components/ui/Table";
import { formatDate, formatDay } from "../../lib/format";
import { PageHeader } from "../PageHeader";
import { PlanFormModal, PlansList } from "../plans/Plans";
import { RunWizard } from "./RunWizard";
import { StatusBar } from "./Status";

/** Test Runs, or (view="plans") Test Plans: each has its own sidebar item. */
export function TestRuns({ view = "runs" }: { view?: "runs" | "plans" }) {
  const { projectId = "" } = useParams();
  const { data: me } = useMe();
  const runs = useRuns(projectId);
  const { byId } = useStatusMap();
  const [creating, setCreating] = useState<"run" | "plan" | null>(null);
  const navigate = useNavigate();

  if (!me) return null;
  const project = me.projects.find((p) => p.id === projectId);
  const canEdit = can(me, projectId, "test_run.edit");

  return (
    <div>
      <PageHeader
        crumbs={[
          { label: project?.name ?? "Project", to: `/projects/${projectId}` },
          { label: view === "plans" ? "Test plans" : "Test runs" },
        ]}
        title={view === "plans" ? "Test plans" : "Test runs"}
        actions={
          canEdit &&
          (view === "plans" ? (
            <Button onClick={() => setCreating("plan")}>
              <Plus className="size-4" /> New test plan
            </Button>
          ) : (
            <Button onClick={() => setCreating("run")}>
              <Plus className="size-4" /> New test run
            </Button>
          ))
        }
      />
      {view === "plans" ? (
        <PlansList
          projectId={projectId}
          canEdit={canEdit}
          onCreate={() => setCreating("plan")}
        />
      ) : runs.isPending ? (
        <PageSpinner />
      ) : !runs.data?.length ? (
        <EmptyState
          icon={Play}
          title="No test runs yet"
          text={
            canEdit
              ? "A test run is one round of testing: pick the cases, assign testers, and record results."
              : "Runs you can work on will appear here."
          }
          action={
            canEdit && (
              <Button onClick={() => setCreating("run")}>
                <Plus className="size-4" /> New test run
              </Button>
            )
          }
        />
      ) : (
        <RunsTable projectId={projectId} runs={runs.data} byId={byId} />
      )}
      {creating === "run" && (
        <RunWizard
          projectId={projectId}
          mode={{ kind: "create" }}
          onClose={() => setCreating(null)}
          onSaved={(run) => {
            setCreating(null);
            navigate(`/projects/${projectId}/runs/${run.id}`);
          }}
        />
      )}
      {creating === "plan" && (
        <PlanFormModal
          projectId={projectId}
          onClose={() => setCreating(null)}
          onSaved={(plan) => {
            setCreating(null);
            navigate(`/projects/${projectId}/plans/${plan.id}`);
          }}
        />
      )}
    </div>
  );
}

/** Runs with their progress. `showPlan` adds the plan under the name; `onRemove` adds a remove button. */
export function RunsTable({
  projectId,
  runs,
  byId,
  showPlan = true,
  onRemove,
  extra,
}: {
  projectId: string;
  runs: Run[];
  byId: Map<string, ResultStatus>;
  showPlan?: boolean;
  onRemove?: (run: Run) => void;
  extra?: ReactNode;
}) {
  return (
    <Table>
      <THead>
        <tr>
          <TH className="w-24">Key</TH>
          <TH>Name</TH>
          <TH className="w-64">Progress</TH>
          <TH className="w-28 text-right">Complete</TH>
          <TH className="w-28">Deadline</TH>
          <TH className="w-24 text-right">Testers</TH>
          {onRemove && (
            <TH className="w-12">
              <span className="sr-only">Remove</span>
            </TH>
          )}
        </tr>
      </THead>
      <tbody>
        {runs.map((run) => (
          <TR key={run.id} className="hover:bg-surface-2">
            <TD className="font-medium whitespace-nowrap text-muted">
              {run.key}
            </TD>
            <TD>
              <Link
                to={`/projects/${projectId}/runs/${run.id}`}
                className="font-medium hover:underline"
              >
                {run.name}
              </Link>
              {run.is_locked && (
                <span
                  className="ml-2 inline-flex items-center gap-1 text-xs text-muted"
                  title={`Locked by ${run.locked_by_name ?? "someone"}`}
                >
                  <Lock className="size-3" /> Locked
                </span>
              )}
              <p className="text-xs text-muted">
                {run.total} case{run.total === 1 ? "" : "s"} · created{" "}
                {formatDate(run.created_at)}
                {run.created_by_name ? ` by ${run.created_by_name}` : ""}
                {showPlan && run.plan_id && (
                  <>
                    {" · "}
                    <Link
                      to={`/projects/${projectId}/plans/${run.plan_id}`}
                      className="inline-flex items-center gap-1 hover:underline"
                    >
                      <FolderKanban className="size-3" aria-hidden />
                      {run.plan_key} {run.plan_name}
                    </Link>
                  </>
                )}
              </p>
            </TD>
            <TD>
              <StatusBar run={run} byId={byId} />
            </TD>
            <TD className="text-right tabular-nums">
              <span className="font-semibold">{run.percent_complete}%</span>
              <span className="block text-xs text-muted">
                {run.completed}/{run.total}
              </span>
            </TD>
            <TD className="whitespace-nowrap">
              {run.deadline ? (
                formatDay(run.deadline)
              ) : (
                <span className="text-muted">—</span>
              )}
            </TD>
            <TD className="text-right tabular-nums">{run.assignee_count}</TD>
            {onRemove && (
              <TD>
                <button
                  type="button"
                  aria-label={`Remove ${run.key} from the plan`}
                  title="Remove from the plan (the run is kept)"
                  onClick={() => onRemove(run)}
                  className="rounded p-1.5 text-muted hover:bg-surface-2 hover:text-danger"
                >
                  <X className="size-4" />
                </button>
              </TD>
            )}
          </TR>
        ))}
        {extra}
      </tbody>
    </Table>
  );
}
