import { Cog } from "lucide-react";

import { useAdminJobs, useProjects } from "../../api/hooks";
import type { Job } from "../../api/types";
import { Badge } from "../../components/ui/Badge";
import { EmptyState } from "../../components/ui/EmptyState";
import { PageSpinner } from "../../components/ui/Spinner";
import { Table, TD, TH, THead, TR } from "../../components/ui/Table";
import { PageHeader } from "../PageHeader";

const KIND_LABELS: Record<string, string> = {
  "cases.import": "Test case import",
  "email.send": "Email",
  "attachments.purge": "Remove purged files",
  "run.report_pdf": "Run report PDF",
  "report.build": "Report",
};

const STATUS: Record<
  Job["status"],
  { label: string; tone: "neutral" | "brand" | "danger" }
> = {
  queued: { label: "Waiting", tone: "neutral" },
  running: { label: "Running", tone: "brand" },
  done: { label: "Done", tone: "neutral" },
  failed: { label: "Failed", tone: "danger" },
};

function when(iso: string | null) {
  return iso
    ? new Date(iso).toLocaleString(undefined, {
        day: "numeric",
        month: "short",
        hour: "2-digit",
        minute: "2-digit",
      })
    : "";
}

function outcome(job: Job) {
  if (job.status === "failed") return job.error ?? "";
  if (job.status === "running") return `${job.progress}%`;
  if (job.status === "done" && job.kind === "cases.import" && job.result)
    return `${job.result.cases} test cases imported`;
  if (job.status === "done" && job.kind === "email.send" && job.result)
    return `Sent to ${job.result.to}`;
  if (job.status === "done" && job.kind === "attachments.purge" && job.result)
    return `${job.result.removed} files removed`;
  return "";
}

export function AdminJobs() {
  const { data: jobs, isPending } = useAdminJobs();
  const { data: projects = [] } = useProjects();
  if (isPending) return <PageSpinner />;
  const projectName = new Map(projects.map((p) => [p.id, p.name]));
  return (
    <div className="max-w-5xl">
      <PageHeader
        title="Background jobs"
        subtitle="Large imports and other work that runs in the background. The last 30 days."
      />
      {!jobs?.length ? (
        <EmptyState
          icon={Cog}
          title="No background jobs yet"
          text="Imports of large files show up here while they run."
        />
      ) : (
        <Table>
          <THead>
            <TR>
              <TH>Job</TH>
              <TH>Project</TH>
              <TH>Started by</TH>
              <TH>Created</TH>
              <TH>Status</TH>
              <TH>Outcome</TH>
            </TR>
          </THead>
          <tbody>
            {jobs.map((j) => (
              <TR key={j.id}>
                <TD className="font-medium">{KIND_LABELS[j.kind] ?? j.kind}</TD>
                <TD>
                  {j.project_id ? (projectName.get(j.project_id) ?? "—") : "—"}
                </TD>
                <TD>{j.created_by_name ?? "—"}</TD>
                <TD className="whitespace-nowrap">{when(j.created_at)}</TD>
                <TD>
                  <Badge tone={STATUS[j.status].tone}>
                    {STATUS[j.status].label}
                  </Badge>
                </TD>
                <TD className="max-w-xs text-sm text-muted">{outcome(j)}</TD>
              </TR>
            ))}
          </tbody>
        </Table>
      )}
    </div>
  );
}
