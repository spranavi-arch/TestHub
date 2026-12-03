import { Lock, Play, Plus } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";

import { can } from "../../lib/perms";
import { useMe, useRuns, useStatusMap } from "../../api/hooks";
import { Button } from "../../components/ui/Button";
import { EmptyState } from "../../components/ui/EmptyState";
import { PageSpinner } from "../../components/ui/Spinner";
import { Table, TD, TH, THead, TR } from "../../components/ui/Table";
import { formatDate, formatDay } from "../../lib/format";
import { PageHeader } from "../PageHeader";
import { RunWizard } from "./RunWizard";
import { StatusBar } from "./Status";

export function TestRuns() {
  const { projectId = "" } = useParams();
  const { data: me } = useMe();
  const runs = useRuns(projectId);
  const { byId } = useStatusMap();
  const [creating, setCreating] = useState(false);
  const navigate = useNavigate();

  if (!me) return null;
  const project = me.projects.find((p) => p.id === projectId);
  const canEdit = can(me, projectId, "test_run.edit");

  return (
    <div>
      <PageHeader
        crumbs={[
          { label: project?.name ?? "Project", to: `/projects/${projectId}` },
          { label: "Test runs" },
        ]}
        title="Test runs"
        actions={
          canEdit && (
            <Button onClick={() => setCreating(true)}>
              <Plus className="size-4" /> New test run
            </Button>
          )
        }
      />
      {runs.isPending ? (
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
              <Button onClick={() => setCreating(true)}>
                <Plus className="size-4" /> New test run
              </Button>
            )
          }
        />
      ) : (
        <Table>
          <THead>
            <tr>
              <TH className="w-24">Key</TH>
              <TH>Name</TH>
              <TH className="w-64">Progress</TH>
              <TH className="w-28 text-right">Complete</TH>
              <TH className="w-28">Deadline</TH>
              <TH className="w-24 text-right">Testers</TH>
            </tr>
          </THead>
          <tbody>
            {runs.data.map((run) => (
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
                <TD className="text-right tabular-nums">
                  {run.assignee_count}
                </TD>
              </TR>
            ))}
          </tbody>
        </Table>
      )}
      {creating && (
        <RunWizard
          projectId={projectId}
          mode={{ kind: "create" }}
          onClose={() => setCreating(false)}
          onSaved={(run) => {
            setCreating(false);
            navigate(`/projects/${projectId}/runs/${run.id}`);
          }}
        />
      )}
    </div>
  );
}
