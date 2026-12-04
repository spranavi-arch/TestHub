import clsx from "clsx";
import { useState } from "react";
import { Link } from "react-router";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
  type TooltipProps,
} from "recharts";

import {
  matrixParams,
  useExecutionMatrix,
  useIssues,
  useMembers,
  useMyWork,
  useProjectDashboard,
  useStatusMap,
  useSuites,
} from "../../api/hooks";
import type {
  Me,
  ProjectDashboard,
  RepositoryStats,
  ResultStatus,
  StatusCount,
} from "../../api/types";
import {
  BarList,
  Card,
  ChartCard,
  CsvLink,
  RangeToggle,
  StackedStatusBar,
  Stat,
  StatusLegend,
  shortDay,
} from "../../components/charts";
import { Avatar, Badge } from "../../components/ui/Badge";
import { Checkbox, Select } from "../../components/ui/Input";
import { PageSpinner } from "../../components/ui/Spinner";
import { Table, TD, TH, THead, TR } from "../../components/ui/Table";
import { formatDay, formatMinutes } from "../../lib/format";
import { can } from "../../lib/perms";
import { StatusPill } from "../runs/Status";
import { ActivityFeed } from "./ActivityFeed";

const AXIS_TICK = { fill: "var(--color-muted)", fontSize: 11 };
const GRID = {
  vertical: false,
  stroke: "var(--color-border)",
  strokeWidth: 1,
} as const;

const PRIORITY_LABELS: Record<string, string> = {
  critical: "Critical",
  high: "High",
  medium: "Medium",
  low: "Low",
};

/** URL of a project dashboard card's CSV download. */
function cardCsv(projectId: string, card: string, params: string) {
  return `/api/v1/projects/${projectId}/dashboard/export.csv?card=${card}&${params}`;
}

/** The body of /projects/:id. Charts need Dashboard › View; others get a simple overview. */
export function ProjectDashboardView({
  projectId,
  me,
}: {
  projectId: string;
  me: Me | undefined;
}) {
  const full = can(me, projectId, "dashboard.view");
  const tz = me?.user.timezone;
  return (
    <div className="space-y-5">
      {full ? (
        <FullDashboard projectId={projectId} />
      ) : (
        <SimpleOverview projectId={projectId} me={me} />
      )}
      <div className={clsx("grid gap-5", !full && "lg:grid-cols-[1fr_2fr]")}>
        {!full && <Members projectId={projectId} />}
        <Card title="Activity">
          <ActivityFeed projectId={projectId} timeZone={tz} />
        </Card>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- full dashboard

function FullDashboard({ projectId }: { projectId: string }) {
  const [days, setDays] = useState<number>(30);
  const { data, isPending, error, isFetching } = useProjectDashboard(
    projectId,
    days,
  );
  const { byId, list } = useStatusMap();

  if (isPending) return <PageSpinner />;
  if (error || !data)
    return (
      <p className="p-8 text-center text-sm text-muted">
        The dashboard couldn't be loaded.
      </p>
    );
  const t = data.tiles;
  const range = `last ${days} days`;
  const csv = (card: string) => cardCsv(projectId, card, `days=${days}`);
  const repo = data.repository;

  return (
    <>
      <div className="flex items-center gap-3">
        <h2 className="mr-auto text-sm font-semibold">
          Overview{" "}
          <span className="font-normal text-muted">
            · results since {formatDay(data.since)}
          </span>
        </h2>
        <RangeToggle days={days} onChange={setDays} busy={isFetching} />
      </div>

      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        <Stat label="Test cases" value={String(t.cases)}>
          {repo
            ? `${repo.automated} automated (${repo.percent_automated}%)`
            : "in the repository"}
        </Stat>
        <Stat label="Active runs" value={String(t.active_runs)}>
          {t.overdue_runs ? `${t.overdue_runs} overdue` : "none overdue"}
        </Stat>
        <Stat label="Complete" value={`${t.percent_complete}%`}>
          {t.active_completed} of {t.active_total} in active runs
        </Stat>
        <Stat label="Results" value={String(t.results)}>
          {range}
        </Stat>
        <Stat
          label="Passed"
          value={t.percent_passed === null ? "—" : `${t.percent_passed}%`}
        >
          {t.passed} of {t.results} results
        </Stat>
        <Stat label="Open issues" value={String(t.open_issues)}>
          not resolved or closed
        </Stat>
      </div>

      <DailyChart
        data={data}
        byId={byId}
        list={list}
        range={range}
        download={csv("daily")}
      />

      <div className="grid gap-5 lg:grid-cols-2">
        <ChartCard
          title="Status of active runs"
          subtitle="Current status of every case in runs that aren't locked."
          empty={!data.status_breakdown.length && "No active runs."}
          download={csv("status")}
          chart={
            <div className="space-y-3 py-2">
              <StackedStatusBar
                counts={data.status_breakdown}
                byId={byId}
                className="h-4"
              />
              <StatusLegend counts={data.status_breakdown} byId={byId} />
            </div>
          }
          table={<StatusTable counts={data.status_breakdown} byId={byId} />}
        />
        <ChartCard
          title="Failure rate by suite"
          subtitle={`Share of results marked Failed, ${range}.`}
          empty={!data.failure_by_suite.length && `No results in the ${range}.`}
          download={csv("suites")}
          chart={
            <BarList
              max={100}
              format={(v) => `${v}%`}
              rows={data.failure_by_suite.map((f) => ({
                key: f.suite_id,
                label: f.suite_name,
                value: f.rate,
                note: `${f.failed} of ${f.total}`,
              }))}
            />
          }
          table={
            <Table>
              <THead>
                <tr>
                  <TH>Suite</TH>
                  <TH className="text-right">Failed</TH>
                  <TH className="text-right">Results</TH>
                  <TH className="text-right">Rate</TH>
                </tr>
              </THead>
              <tbody>
                {data.failure_by_suite.map((f) => (
                  <TR key={f.suite_id}>
                    <TD className="py-1.5">{f.suite_name}</TD>
                    <TD className="py-1.5 text-right tabular-nums">
                      {f.failed}
                    </TD>
                    <TD className="py-1.5 text-right tabular-nums">
                      {f.total}
                    </TD>
                    <TD className="py-1.5 text-right tabular-nums">
                      {f.rate}%
                    </TD>
                  </TR>
                ))}
              </tbody>
            </Table>
          }
        />
      </div>

      <div className="grid gap-5 lg:grid-cols-2">
        <PeopleChart
          title="Work distribution"
          subtitle="Cases assigned in active runs, and how many have a final result."
          rows={data.workload.filter((w) => w.assigned)}
          series={[
            { key: "assigned", name: "Assigned", ref: true },
            { key: "completed", name: "Completed" },
          ]}
          empty="No cases in active runs."
          format={(v) => String(v)}
          download={csv("people")}
        />
        <PeopleChart
          title="Planned vs actual time"
          subtitle={`Estimates of assigned cases against time logged, ${range}. Minutes.`}
          rows={data.workload.filter(
            (w) => w.estimate_minutes || w.time_spent_minutes,
          )}
          series={[
            { key: "estimate_minutes", name: "Estimate", ref: true },
            { key: "time_spent_minutes", name: "Time spent" },
          ]}
          empty="No estimates or logged time yet."
          format={(v) => formatMinutes(v) || "0m"}
          download={csv("people")}
        />
      </div>

      {repo && (
        <Repository
          projectId={projectId}
          repo={repo}
          download={csv("automation")}
        />
      )}

      <Matrix projectId={projectId} byId={byId} />
    </>
  );
}

type DailyRow = { date: string; total: number } & Record<
  string,
  number | string
>;

function DailyChart({
  data,
  byId,
  list,
  range,
  download,
}: {
  data: ProjectDashboard;
  byId: Map<string, ResultStatus>;
  list: ResultStatus[];
  range: string;
  download: string;
}) {
  const used = new Set(
    data.daily.flatMap((d) => d.counts.map((c) => c.status_id)),
  );
  const series = list.filter((s) => used.has(s.id));
  const rows: DailyRow[] = data.daily.map((d) => {
    const row: DailyRow = { date: d.date, total: 0 };
    for (const c of d.counts) {
      row[c.status_id] = c.count;
      row.total += c.count;
    }
    return row;
  });
  const withResults = rows.filter((r) => r.total > 0);
  return (
    <ChartCard
      title="Results per day"
      subtitle={`Results recorded each day by status, ${range}.`}
      empty={!withResults.length && `No results in the ${range}.`}
      download={download}
      chart={
        <div
          className="h-64"
          role="img"
          aria-label={`Results per day: ${withResults.reduce((n, r) => n + r.total, 0)} in total`}
        >
          <ResponsiveContainer width="100%" height="100%">
            <BarChart
              data={rows}
              margin={{ top: 8, right: 8, bottom: 0, left: -16 }}
            >
              <CartesianGrid {...GRID} />
              <XAxis
                dataKey="date"
                tickFormatter={shortDay}
                tick={AXIS_TICK}
                tickLine={false}
                axisLine={{ stroke: "var(--color-border)" }}
                minTickGap={24}
              />
              <YAxis
                allowDecimals={false}
                tick={AXIS_TICK}
                tickLine={false}
                axisLine={false}
              />
              <Tooltip
                content={<DailyTooltip byId={byId} />}
                cursor={{ fill: "var(--color-surface-2)" }}
              />
              <Legend
                verticalAlign="top"
                align="right"
                height={28}
                iconType="circle"
                iconSize={8}
                wrapperStyle={{ fontSize: 12 }}
                formatter={(value) => (
                  <span style={{ color: "var(--color-muted)" }}>{value}</span>
                )}
              />
              {series.map((s) => (
                <Bar
                  key={s.id}
                  dataKey={s.id}
                  name={s.name}
                  stackId="day"
                  fill={s.color}
                  stroke="var(--color-surface)"
                  strokeWidth={1}
                  maxBarSize={28}
                  isAnimationActive={false}
                />
              ))}
            </BarChart>
          </ResponsiveContainer>
        </div>
      }
      table={
        <Table>
          <THead>
            <tr>
              <TH>Day</TH>
              {series.map((s) => (
                <TH key={s.id} className="text-right">
                  {s.name}
                </TH>
              ))}
              <TH className="text-right">Total</TH>
            </tr>
          </THead>
          <tbody>
            {withResults.map((r) => (
              <TR key={r.date}>
                <TD className="py-1.5">{formatDay(r.date)}</TD>
                {series.map((s) => (
                  <TD key={s.id} className="py-1.5 text-right tabular-nums">
                    {r[s.id] ?? 0}
                  </TD>
                ))}
                <TD className="py-1.5 text-right font-medium tabular-nums">
                  {r.total}
                </TD>
              </TR>
            ))}
          </tbody>
        </Table>
      }
    />
  );
}

function DailyTooltip({
  active,
  payload,
  label,
  byId,
}: TooltipProps<number, string> & { byId: Map<string, ResultStatus> }) {
  if (!active || !payload?.length) return null;
  const row = payload[0].payload as DailyRow;
  return (
    <div className="rounded-md border border-border bg-surface px-3 py-2 text-xs shadow-md">
      <p className="mb-1 font-medium">
        {formatDay(String(label))} · {row.total} result
        {row.total === 1 ? "" : "s"}
      </p>
      {[...payload].reverse().map((p) => {
        const s = byId.get(String(p.dataKey));
        if (!p.value) return null;
        return (
          <p key={String(p.dataKey)} className="flex items-center gap-2">
            <span
              className="size-2 rounded-full"
              style={{ backgroundColor: s?.color }}
              aria-hidden
            />
            <span className="text-muted">{s?.name}</span>
            <span className="ml-auto pl-3 font-medium tabular-nums">
              {p.value}
            </span>
          </p>
        );
      })}
    </div>
  );
}

function StatusTable({
  counts,
  byId,
}: {
  counts: StatusCount[];
  byId: Map<string, ResultStatus>;
}) {
  const total = counts.reduce((n, c) => n + c.count, 0);
  return (
    <Table>
      <THead>
        <tr>
          <TH>Status</TH>
          <TH className="text-right">Cases</TH>
          <TH className="text-right">Share</TH>
        </tr>
      </THead>
      <tbody>
        {counts.map((c) => (
          <TR key={c.status_id}>
            <TD className="py-1.5">
              <StatusPill status={byId.get(c.status_id)} />
            </TD>
            <TD className="py-1.5 text-right tabular-nums">{c.count}</TD>
            <TD className="py-1.5 text-right tabular-nums">
              {total ? Math.round((100 * c.count) / total) : 0}%
            </TD>
          </TR>
        ))}
      </tbody>
    </Table>
  );
}

type Person = ProjectDashboard["workload"][number];
type PersonKey =
  "assigned" | "completed" | "estimate_minutes" | "time_spent_minutes";

/** Grouped horizontal bars per person, two series on one axis. */
function PeopleChart({
  title,
  subtitle,
  rows,
  series,
  empty,
  format,
  download,
}: {
  title: string;
  subtitle: string;
  rows: Person[];
  series: { key: PersonKey; name: string; ref?: boolean }[];
  empty: string;
  format: (v: number) => string;
  download: string;
}) {
  const color = (ref?: boolean) =>
    ref ? "var(--color-chart-ref)" : "var(--color-chart-1)";
  return (
    <ChartCard
      title={title}
      subtitle={subtitle}
      empty={!rows.length && empty}
      download={download}
      chart={
        <div
          style={{ height: Math.max(140, 48 * rows.length + 48) }}
          role="img"
          aria-label={`${title} for ${rows.length} people`}
        >
          <ResponsiveContainer width="100%" height="100%">
            <BarChart
              data={rows}
              layout="vertical"
              margin={{ top: 0, right: 16, bottom: 0, left: 0 }}
              barGap={2}
              barCategoryGap="25%"
            >
              <CartesianGrid
                horizontal={false}
                stroke="var(--color-border)"
                strokeWidth={1}
              />
              <XAxis
                type="number"
                allowDecimals={false}
                tick={AXIS_TICK}
                tickLine={false}
                axisLine={false}
                tickFormatter={(v: number) => format(v)}
              />
              <YAxis
                type="category"
                dataKey="name"
                width={110}
                tick={{ fill: "var(--color-fg)", fontSize: 12 }}
                tickLine={false}
                axisLine={{ stroke: "var(--color-border)" }}
              />
              <Tooltip
                cursor={{ fill: "var(--color-surface-2)" }}
                content={<PeopleTooltip format={format} />}
              />
              <Legend
                verticalAlign="top"
                align="right"
                height={28}
                iconType="square"
                iconSize={8}
                wrapperStyle={{ fontSize: 12 }}
                formatter={(value) => (
                  <span style={{ color: "var(--color-muted)" }}>{value}</span>
                )}
              />
              {series.map((s) => (
                <Bar
                  key={s.key}
                  dataKey={s.key}
                  name={s.name}
                  fill={color(s.ref)}
                  radius={[0, 4, 4, 0]}
                  maxBarSize={14}
                  isAnimationActive={false}
                />
              ))}
            </BarChart>
          </ResponsiveContainer>
        </div>
      }
      table={
        <Table>
          <THead>
            <tr>
              <TH>Person</TH>
              {series.map((s) => (
                <TH key={s.key} className="text-right">
                  {s.name}
                </TH>
              ))}
            </tr>
          </THead>
          <tbody>
            {rows.map((r) => (
              <TR key={r.user_id ?? "none"}>
                <TD className={clsx("py-1.5", !r.user_id && "text-muted")}>
                  {r.name}
                </TD>
                {series.map((s) => (
                  <TD key={s.key} className="py-1.5 text-right tabular-nums">
                    {format(r[s.key])}
                  </TD>
                ))}
              </TR>
            ))}
          </tbody>
        </Table>
      }
    />
  );
}

function PeopleTooltip({
  active,
  payload,
  label,
  format,
}: TooltipProps<number, string> & { format: (v: number) => string }) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-md border border-border bg-surface px-3 py-2 text-xs shadow-md">
      <p className="mb-1 font-medium">{label}</p>
      {payload.map((p) => (
        <p key={String(p.dataKey)} className="flex items-center gap-2">
          <span
            className="size-2 rounded-sm"
            style={{ backgroundColor: p.color }}
            aria-hidden
          />
          <span className="text-muted">{p.name}</span>
          <span className="ml-auto pl-3 font-medium tabular-nums">
            {format(Number(p.value ?? 0))}
          </span>
        </p>
      ))}
    </div>
  );
}

// ---------------------------------------------------------------- automation and coverage

function Repository({
  projectId,
  repo,
  download,
}: {
  projectId: string;
  repo: RepositoryStats;
  download: string;
}) {
  const suites = repo.by_suite.filter((s) => s.cases > 0);
  const pct = (part: number, whole: number) =>
    whole ? Math.round((100 * part) / whole) : 0;
  return (
    <div className="grid gap-5 lg:grid-cols-2">
      <ChartCard
        title="Automation by suite"
        subtitle={`Share of each suite's test cases marked Automated. ${repo.automated} of ${repo.cases} in all (${repo.percent_automated}%).`}
        empty={!suites.length && "No test cases yet."}
        download={download}
        chart={
          <BarList
            max={100}
            format={(v) => `${v}%`}
            rows={suites.map((s) => ({
              key: s.suite_id,
              label: s.suite_name,
              value: pct(s.automated, s.cases),
              note: `${s.automated} of ${s.cases}`,
            }))}
          />
        }
        table={
          <Table>
            <THead>
              <tr>
                <TH>Suite</TH>
                <TH className="text-right">Cases</TH>
                <TH className="text-right">Automated</TH>
                <TH className="text-right">Manual</TH>
                <TH className="text-right">Automated %</TH>
              </tr>
            </THead>
            <tbody>
              {suites.map((s) => (
                <TR key={s.suite_id}>
                  <TD className="py-1.5">{s.suite_name}</TD>
                  <TD className="py-1.5 text-right tabular-nums">{s.cases}</TD>
                  <TD className="py-1.5 text-right tabular-nums">
                    {s.automated}
                  </TD>
                  <TD className="py-1.5 text-right tabular-nums">
                    {s.cases - s.automated}
                  </TD>
                  <TD className="py-1.5 text-right tabular-nums">
                    {pct(s.automated, s.cases)}%
                  </TD>
                </TR>
              ))}
            </tbody>
          </Table>
        }
      />
      <Card
        title="Test cases and coverage"
        subtitle="Live test cases by priority and type."
      >
        <div className="space-y-4">
          <div>
            <h3 className="mb-2 text-xs font-medium text-muted">Priority</h3>
            <BarList
              rows={repo.by_priority.map((p) => ({
                key: p.label,
                label: PRIORITY_LABELS[p.label] ?? p.label,
                value: p.count,
              }))}
            />
          </div>
          <div>
            <h3 className="mb-2 text-xs font-medium text-muted">Type</h3>
            {repo.by_type.length ? (
              <BarList
                rows={repo.by_type.slice(0, 6).map((p) => ({
                  key: p.label,
                  label: p.label,
                  value: p.count,
                }))}
              />
            ) : (
              <p className="text-sm text-muted">No test cases yet.</p>
            )}
          </div>
        </div>
        {repo.requirements !== null && (
          <p className="mt-4 border-t border-border pt-3 text-sm">
            {repo.uncovered_requirements ? (
              <Link
                to={`/projects/${projectId}/requirements?uncovered=1`}
                className="font-medium text-brand hover:underline"
              >
                {repo.uncovered_requirements} of {repo.requirements}{" "}
                requirements have no test cases
              </Link>
            ) : repo.requirements ? (
              <span className="text-muted">
                All {repo.requirements} requirements have test cases.
              </span>
            ) : (
              <span className="text-muted">No requirements yet.</span>
            )}
          </p>
        )}
      </Card>
    </div>
  );
}

// ---------------------------------------------------------------- execution matrix

function Matrix({
  projectId,
  byId,
}: {
  projectId: string;
  byId: Map<string, ResultStatus>;
}) {
  const [suiteId, setSuiteId] = useState("");
  const [failingOnly, setFailingOnly] = useState(false);
  const [flakyOnly, setFlakyOnly] = useState(false);
  const suites = useSuites(projectId);
  const params = {
    suite_id: suiteId || undefined,
    failing_only: failingOnly,
    flaky_only: flakyOnly,
  };
  const { data, isPending, isFetching } = useExecutionMatrix(projectId, params);

  return (
    <Card
      title="Execution matrix"
      subtitle="Each case's current status in the last 10 runs, oldest on the left. Cases with a failure come first. Flaky: both passed and failed in these runs."
      action={
        <div className="flex flex-wrap items-center justify-end gap-3">
          <Select
            aria-label="Suite"
            className="h-8 w-44 text-xs"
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
          <label className="flex items-center gap-1.5 text-xs whitespace-nowrap">
            <Checkbox
              checked={failingOnly}
              onChange={(e) => setFailingOnly(e.target.checked)}
            />
            Only cases with a failure
          </label>
          <label className="flex items-center gap-1.5 text-xs whitespace-nowrap">
            <Checkbox
              checked={flakyOnly}
              onChange={(e) => setFlakyOnly(e.target.checked)}
            />
            Only flaky cases
            {data ? ` (${data.flaky_cases})` : ""}
          </label>
          <CsvLink
            href={cardCsv(projectId, "matrix", matrixParams(params).toString())}
            label="Execution matrix"
          />
        </div>
      }
    >
      {isPending || !data ? (
        <PageSpinner />
      ) : !data.runs.length ? (
        <p className="py-6 text-center text-sm text-muted">No runs yet.</p>
      ) : !data.rows.length ? (
        <p className="py-6 text-center text-sm text-muted">
          {flakyOnly
            ? "No flaky cases in these runs."
            : failingOnly
              ? "No case has failed in these runs."
              : "No cases in these runs."}
        </p>
      ) : (
        <div
          className={clsx(
            "max-h-[28rem] overflow-auto",
            isFetching && "opacity-70",
          )}
        >
          <table className="w-full border-separate border-spacing-0 text-sm">
            <thead className="sticky top-0 z-10 bg-surface">
              <tr>
                <th className="border-b border-border py-2 pr-3 text-left text-xs font-medium text-muted">
                  Case
                </th>
                {data.runs.map((r) => (
                  <th
                    key={r.id}
                    className="border-b border-border px-1 py-2 text-center text-xs font-medium text-muted"
                    title={`${r.key} · ${r.name} · ${formatDay(r.created_at.slice(0, 10))}`}
                  >
                    <Link
                      to={`/projects/${projectId}/runs/${r.id}`}
                      className="hover:text-fg hover:underline"
                    >
                      {r.key}
                    </Link>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data.rows.map((row) => (
                <tr key={row.case_id} className="hover:bg-surface-2">
                  <td className="max-w-80 border-b border-border py-1.5 pr-3">
                    <Link
                      to={`/projects/${projectId}/cases?case=${row.case_id}`}
                      className="flex min-w-0 items-baseline gap-2 hover:underline"
                      title={`${row.title} · ${row.suite_name}`}
                    >
                      <span className="shrink-0 text-xs text-muted tabular-nums">
                        {row.key}
                      </span>
                      <span className="truncate">{row.title}</span>
                      {row.flaky && <Badge>Flaky</Badge>}
                    </Link>
                  </td>
                  {row.cells.map((sid, i) => {
                    const s = sid ? byId.get(sid) : undefined;
                    const run = data.runs[i];
                    const label = s
                      ? `${run.key}: ${s.name}`
                      : `${run.key}: not in this run`;
                    return (
                      <td
                        key={run.id}
                        className="border-b border-border px-1 py-1.5 text-center"
                      >
                        <span
                          className={clsx(
                            "mx-auto block h-4 w-6 rounded-sm",
                            !s && "border border-dashed border-border",
                          )}
                          style={s ? { backgroundColor: s.color } : undefined}
                          title={label}
                          aria-label={label}
                          role="img"
                        />
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {data && data.runs.length > 0 && (
        <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted">
          {[...byId.values()]
            .sort((a, b) => a.position - b.position)
            .map((s) => (
              <span key={s.id} className="inline-flex items-center gap-1.5">
                <span
                  className="h-2.5 w-3.5 rounded-sm"
                  style={{ backgroundColor: s.color }}
                  aria-hidden
                />
                {s.name}
              </span>
            ))}
          <span className="inline-flex items-center gap-1.5">
            <span
              className="h-2.5 w-3.5 rounded-sm border border-dashed border-border"
              aria-hidden
            />
            Not in run
          </span>
          {data.limited && (
            <span className="ml-auto">
              Showing 200 of {data.total_cases} cases. Filter by suite to see
              the rest.
            </span>
          )}
        </div>
      )}
    </Card>
  );
}

// ---------------------------------------------------------------- simple overview

const OPEN_ISSUES = ["new", "in_progress", "blocked"];

function SimpleOverview({
  projectId,
  me,
}: {
  projectId: string;
  me: Me | undefined;
}) {
  const work = useMyWork();
  const canIssues = can(me, projectId, "issue.view");
  const issues = useIssues(
    projectId,
    { assignee_id: me?.user.id, status: OPEN_ISSUES },
    canIssues && !!me,
  );
  const runs = (work.data?.runs ?? []).filter(
    (r) => r.project_id === projectId && r.my_completed < r.my_total,
  );
  const myIssues = issues.data?.items ?? [];
  const loading = work.isPending || (canIssues && issues.isPending);

  return (
    <Card
      title="My open work here"
      subtitle="Runs with cases assigned to you that still need a result, and issues assigned to you."
    >
      {loading ? (
        <PageSpinner />
      ) : !runs.length && !myIssues.length ? (
        <p className="py-4 text-sm text-muted">
          Nothing assigned to you in this project right now.
        </p>
      ) : (
        <div className="grid gap-5 md:grid-cols-2">
          <div>
            <h3 className="mb-2 text-xs font-medium text-muted">
              Test runs ({runs.length})
            </h3>
            {runs.length ? (
              <ul className="space-y-2">
                {runs.map((r) => (
                  <li key={r.id}>
                    <Link
                      to={`/projects/${projectId}/runs/${r.id}?mine=1`}
                      className="flex items-center gap-3 rounded-md border border-border px-3 py-2 text-sm hover:border-brand"
                    >
                      <span className="text-xs text-muted">{r.key}</span>
                      <span className="mr-auto truncate font-medium">
                        {r.name}
                      </span>
                      <span className="text-xs whitespace-nowrap tabular-nums text-muted">
                        {r.my_total - r.my_completed} left
                        {r.deadline && ` · due ${formatDay(r.deadline)}`}
                      </span>
                    </Link>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-sm text-muted">No open runs.</p>
            )}
          </div>
          {canIssues && (
            <div>
              <h3 className="mb-2 text-xs font-medium text-muted">
                Issues ({myIssues.length})
              </h3>
              {myIssues.length ? (
                <ul className="space-y-2">
                  {myIssues.map((i) => (
                    <li key={i.id}>
                      <Link
                        to={`/projects/${projectId}/issues?issue=${i.id}`}
                        className="flex items-center gap-3 rounded-md border border-border px-3 py-2 text-sm hover:border-brand"
                      >
                        <span className="text-xs text-muted">{i.key}</span>
                        <span className="mr-auto truncate font-medium">
                          {i.title}
                        </span>
                        <Badge>{i.status.replace("_", " ")}</Badge>
                      </Link>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-sm text-muted">No open issues.</p>
              )}
            </div>
          )}
        </div>
      )}
    </Card>
  );
}

function Members({ projectId }: { projectId: string }) {
  const members = useMembers(projectId);
  return (
    <Card title={`Members (${members.data?.length ?? 0})`}>
      {members.isPending ? (
        <PageSpinner />
      ) : (
        <ul className="space-y-3">
          {members.data?.map((m) => (
            <li key={m.user_id} className="flex items-center gap-3">
              <Avatar initials={m.initials} />
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm font-medium">
                  {m.name}{" "}
                  {!m.is_active && (
                    <span className="text-xs text-muted">(deactivated)</span>
                  )}
                </p>
              </div>
              <Badge tone="brand">{m.role_name}</Badge>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
