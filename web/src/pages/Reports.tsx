import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, FileBarChart } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import { api, errorText } from "../api/client";
import type { Run, Suite } from "../api/types";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Field } from "../components/ui/Field";
import { Checkbox, Input, Select } from "../components/ui/Input";
import { EmptyState } from "../components/ui/EmptyState";
import { PageSpinner } from "../components/ui/Spinner";
import { Table, TD, TH, THead, TR } from "../components/ui/Table";
import { useToast } from "../components/ui/Toast";
import { formatBytes, formatDateTime } from "../lib/format";
import { PageHeader } from "./PageHeader";

type Scope = "run" | "project" | "projects";
interface ReportType {
  type: string;
  title: string;
  scope: Scope;
  needs: string | null;
}
interface ReportProject {
  id: string;
  key: string;
  name: string;
  can_issues: boolean;
  can_requirements: boolean;
}
interface RecentReport {
  job_id: string;
  title: string;
  filename: string | null;
  status: "queued" | "running" | "done" | "failed";
  error: string | null;
  expired: boolean;
  size: number | null;
  created_at: string;
}

const DESCRIPTIONS: Record<string, string> = {
  run: "One test run: every case with its status, assignee and latest result, by section and by person.",
  project_summary:
    "A project over a period: results per day, active runs, failure rate by suite, workload and automation.",
  execution_history:
    "The latest results of each case across a project's recent runs, to spot failing and flaky cases.",
  traceability:
    "Each requirement with its linked cases, their latest results and linked issues. Requirements without cases are flagged.",
  defects:
    "Issues raised in a period, by status, with the run and case each was found in.",
  team_activity:
    "Results each person recorded in the period, and the work still waiting for them, across your projects.",
  project_comparison:
    "Your projects side by side over a period: cases, active runs, results and pass rate.",
};
const PERIODS = [7, 30, 90];

const recentKey = ["reports", "recent"] as const;

/** /reports: create a report as PDF or CSV, then download it from "Your recent reports". */
export function Reports() {
  const toast = useToast();
  const qc = useQueryClient();
  const types = useQuery({
    queryKey: ["reports", "types"],
    queryFn: () =>
      api<{ types: ReportType[]; projects: ReportProject[] }>("/reports/types"),
  });
  // Reports just asked for: polled for until they show up (the list can be read a moment before
  // the new job is saved) and finish.
  const [asked, setAsked] = useState<string[]>([]);
  const recent = useQuery({
    queryKey: recentKey,
    queryFn: () => api<RecentReport[]>("/reports/recent"),
    refetchInterval: (q) => {
      const rows = q.state.data ?? [];
      const waiting =
        rows.some((r) => r.status === "queued" || r.status === "running") ||
        asked.some((id) => !rows.some((r) => r.job_id === id));
      return waiting ? 1500 : false;
    },
  });

  const [type, setType] = useState("project_summary");
  const [format, setFormat] = useState<"pdf" | "csv">("pdf");
  const [projectId, setProjectId] = useState("");
  const [runId, setRunId] = useState("");
  const [days, setDays] = useState(30);
  const [customDays, setCustomDays] = useState(false);
  const [runs, setRuns] = useState(10);
  const [suiteId, setSuiteId] = useState("");
  const [failingOnly, setFailingOnly] = useState(false);
  const [flakyOnly, setFlakyOnly] = useState(false);

  const projects = types.data?.projects ?? [];
  const chosen = types.data?.types.find((t) => t.type === type);
  const scope = chosen?.scope;
  const project = projects.find((p) => p.id === projectId);

  // Default to the first project once the list arrives.
  useEffect(() => {
    if (!projectId && projects.length) setProjectId(projects[0].id);
  }, [projectId, projects]);

  const runList = useQuery({
    queryKey: ["projects", projectId, "runs"],
    queryFn: () => api<Run[]>(`/projects/${projectId}/runs`),
    enabled: !!projectId && scope === "run",
  });
  const suites = useQuery({
    queryKey: ["projects", projectId, "suites"],
    queryFn: () => api<Suite[]>(`/projects/${projectId}/suites`),
    enabled: !!projectId && type === "execution_history",
  });
  useEffect(() => setRunId(""), [projectId]);
  useEffect(() => setSuiteId(""), [projectId]);

  const missing = useMemo(() => {
    if (!chosen || scope === "projects" || !project) return null;
    if (chosen.needs === "issue.view" && !project.can_issues)
      return "You need Issues › View in this project for this report.";
    if (chosen.needs === "requirement.view" && !project.can_requirements)
      return "You need Requirements › View in this project for this report.";
    return null;
  }, [chosen, scope, project]);

  const create = useMutation({
    mutationFn: () =>
      api<{ job_id: string }>("/reports", {
        method: "POST",
        body: {
          type,
          format,
          project_id: scope === "projects" ? null : projectId || null,
          run_id: scope === "run" ? runId || null : null,
          days,
          runs,
          suite_id: suiteId || null,
          failing_only: failingOnly,
          flaky_only: flakyOnly,
        },
      }),
    onSuccess: (r) => {
      setAsked((ids) => [...ids, r.job_id]);
      toast("Creating your report. It appears below when it's ready.", "success");
      void qc.invalidateQueries({ queryKey: recentKey });
    },
    onError: (e) => toast(errorText(e), "error"),
  });

  if (types.isPending) return <PageSpinner />;
  if (types.error)
    return (
      <p className="p-8 text-center text-sm text-muted">
        Reports couldn't be loaded.
      </p>
    );
  if (!projects.length)
    return (
      <div className="mx-auto max-w-4xl">
        <PageHeader title="Reports" />
        <EmptyState
          icon={FileBarChart}
          title="No reports for you yet"
          text="Reports need Reports › View in a project. Ask an admin if you need them."
        />
      </div>
    );

  const usesPeriod = ["project_summary", "defects", "team_activity", "project_comparison"].includes(type);
  const ready =
    !!chosen &&
    !missing &&
    (scope === "projects" || !!projectId) &&
    (scope !== "run" || !!runId);

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <PageHeader
        title="Reports"
        subtitle="Create a report as a PDF to share or a CSV for Excel. Reports are kept for 1 day."
      />

      <section className="rounded-lg border border-border bg-surface p-5">
        <form
          className="grid gap-5 md:grid-cols-[16rem_1fr]"
          onSubmit={(e) => {
            e.preventDefault();
            if (ready) create.mutate();
          }}
        >
          <fieldset>
            <legend className="mb-2 text-sm font-medium">Report</legend>
            <div className="space-y-1" role="radiogroup">
              {types.data!.types.map((t) => (
                <label
                  key={t.type}
                  className={
                    "flex cursor-pointer items-center gap-2 rounded-md px-2.5 py-1.5 text-sm " +
                    (t.type === type ? "bg-brand/10 font-medium text-brand" : "hover:bg-surface-2")
                  }
                >
                  <input
                    type="radio"
                    name="report-type"
                    className="accent-brand"
                    checked={t.type === type}
                    onChange={() => setType(t.type)}
                  />
                  {t.title}
                </label>
              ))}
            </div>
          </fieldset>

          <div className="space-y-4">
            <p className="text-sm text-muted">{DESCRIPTIONS[type]}</p>

            {scope !== "projects" && (
              <Field label="Project" htmlFor="report-project">
                <Select
                  id="report-project"
                  value={projectId}
                  onChange={(e) => setProjectId(e.target.value)}
                >
                  {projects.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.key} · {p.name}
                    </option>
                  ))}
                </Select>
              </Field>
            )}
            {scope === "projects" && (
              <p className="text-sm">
                Covers {projects.length === 1 ? "your project" : `your ${projects.length} projects`}{" "}
                with Reports access.
              </p>
            )}

            {scope === "run" && (
              <Field label="Test run" htmlFor="report-run">
                <Select
                  id="report-run"
                  value={runId}
                  onChange={(e) => setRunId(e.target.value)}
                  disabled={runList.isPending}
                >
                  <option value="">
                    {runList.isPending ? "Loading runs…" : runList.data?.length ? "Choose a run" : "No runs in this project"}
                  </option>
                  {runList.data?.map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.key} · {r.name}
                    </option>
                  ))}
                </Select>
              </Field>
            )}

            {usesPeriod && (
              <Field label="Period" htmlFor="report-days">
                <div className="flex flex-wrap items-center gap-2">
                  {PERIODS.map((d) => (
                    <Button
                      key={d}
                      type="button"
                      size="sm"
                      variant={!customDays && days === d ? "primary" : "secondary"}
                      onClick={() => {
                        setCustomDays(false);
                        setDays(d);
                      }}
                    >
                      Last {d} days
                    </Button>
                  ))}
                  <Button
                    type="button"
                    size="sm"
                    variant={customDays ? "primary" : "secondary"}
                    onClick={() => setCustomDays(true)}
                  >
                    Custom
                  </Button>
                  {customDays && (
                    <span className="flex items-center gap-1.5 text-sm">
                      Last
                      <Input
                        id="report-days"
                        type="number"
                        min={1}
                        max={366}
                        className="w-20"
                        value={days}
                        onChange={(e) =>
                          setDays(Math.min(366, Math.max(1, Number(e.target.value) || 1)))
                        }
                      />
                      days
                    </span>
                  )}
                </div>
              </Field>
            )}

            {type === "execution_history" && (
              <div className="grid gap-4 sm:grid-cols-2">
                <Field label="Recent runs" htmlFor="report-runs">
                  <Select
                    id="report-runs"
                    value={runs}
                    onChange={(e) => setRuns(Number(e.target.value))}
                  >
                    {[5, 10, 15, 20].map((n) => (
                      <option key={n} value={n}>
                        Last {n} runs
                      </option>
                    ))}
                  </Select>
                </Field>
                <Field label="Suite" htmlFor="report-suite">
                  <Select
                    id="report-suite"
                    value={suiteId}
                    onChange={(e) => setSuiteId(e.target.value)}
                  >
                    <option value="">All suites</option>
                    {suites.data?.map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.name}
                      </option>
                    ))}
                  </Select>
                </Field>
                <label className="flex items-center gap-2 text-sm">
                  <Checkbox checked={failingOnly} onChange={(e) => setFailingOnly(e.target.checked)} />
                  Only cases failing now
                </label>
                <label className="flex items-center gap-2 text-sm">
                  <Checkbox checked={flakyOnly} onChange={(e) => setFlakyOnly(e.target.checked)} />
                  Only flaky cases
                </label>
              </div>
            )}

            <fieldset>
              <legend className="mb-1.5 text-sm font-medium">Format</legend>
              <div className="flex gap-4 text-sm">
                <label className="flex items-center gap-2">
                  <input type="radio" name="report-format" className="accent-brand" checked={format === "pdf"} onChange={() => setFormat("pdf")} />
                  PDF, to share
                </label>
                <label className="flex items-center gap-2">
                  <input type="radio" name="report-format" className="accent-brand" checked={format === "csv"} onChange={() => setFormat("csv")} />
                  CSV, for Excel (a zip when there are several tables)
                </label>
              </div>
            </fieldset>

            {missing && <p className="text-sm text-danger">{missing}</p>}

            <Button type="submit" disabled={!ready} loading={create.isPending}>
              Create report
            </Button>
          </div>
        </form>
      </section>

      <section>
        <h2 className="mb-2 text-base font-semibold">Your recent reports</h2>
        {recent.isPending ? (
          <PageSpinner />
        ) : !recent.data?.length ? (
          <p className="rounded-lg border border-dashed border-border p-6 text-center text-sm text-muted">
            Reports you create appear here.
          </p>
        ) : (
          <Table aria-label="Your recent reports">
              <THead>
                <tr>
                  <TH>Report</TH>
                  <TH>Created</TH>
                  <TH>Status</TH>
                  <TH className="text-right">File</TH>
                </tr>
              </THead>
              <tbody>
                {recent.data.map((r) => (
                  <TR key={r.job_id}>
                    <TD>
                      <div className="font-medium">{r.title}</div>
                      {r.filename && <div className="text-xs text-muted">{r.filename}</div>}
                    </TD>
                    <TD className="whitespace-nowrap">{formatDateTime(r.created_at)}</TD>
                    <TD>
                      {r.status === "done" ? (
                        r.expired ? <Badge>Expired</Badge> : <Badge tone="brand">Ready</Badge>
                      ) : r.status === "failed" ? (
                        <span title={r.error ?? undefined}>
                          <Badge tone="danger">Failed</Badge>
                          {r.error && <span className="ml-2 text-xs text-muted">{r.error}</span>}
                        </span>
                      ) : (
                        <Badge tone="brand">Preparing…</Badge>
                      )}
                    </TD>
                    <TD className="text-right">
                      {r.status === "done" && !r.expired && (
                        <a
                          href={`/api/v1/jobs/${r.job_id}/download`}
                          className="inline-flex items-center gap-1.5 text-sm font-medium text-brand hover:underline"
                        >
                          <Download className="size-4" aria-hidden />
                          Download
                          {r.size != null && (
                            <span className="text-xs font-normal text-muted">({formatBytes(r.size)})</span>
                          )}
                        </a>
                      )}
                    </TD>
                  </TR>
                ))}
              </tbody>
          </Table>
        )}
      </section>
    </div>
  );
}
