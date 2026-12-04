import { EyeOff } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
  type TooltipProps,
} from "recharts";

import { useMe, useRunDashboard, useStatusMap } from "../../api/hooks";
import type {
  BurndownPoint,
  ResultStatus,
  RunDashboard,
} from "../../api/types";
import {
  BarList,
  Card,
  ChartCard,
  CsvLink,
  StackedStatusBar,
  Stat,
  shortDay,
} from "../../components/charts";
import { PageSpinner } from "../../components/ui/Spinner";
import { Table, TD, TH, THead, TR } from "../../components/ui/Table";
import {
  formatDateTime,
  formatDay,
  formatMinutes,
  timeAgo,
} from "../../lib/format";
import { StatusPill } from "./Status";

const HIDDEN_TIME = "Hidden: seeing other people's time needs Dashboard › View";

/** Run dashboard: progress, status tiles, burndown, breakdowns and workload. */
export function RunDashboardView({
  runId,
  onStatus,
}: {
  runId: string;
  /** Open the Cases tab filtered to this status. */
  onStatus?: (statusId: string) => void;
}) {
  const { data, isPending, error } = useRunDashboard(runId);
  const { byId, list } = useStatusMap();
  if (isPending) return <PageSpinner />;
  if (error || !data) {
    return (
      <p className="p-8 text-center text-sm text-muted">
        The dashboard couldn't be loaded.
      </p>
    );
  }
  const { run } = data;
  const count = new Map(data.status_counts.map((c) => [c.status_id, c.count]));
  return (
    <div className="space-y-5 p-5">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Complete" value={`${run.percent_complete}%`}>
          {run.completed} of {run.total} cases have a final result
        </Stat>
        <Stat label="Remaining" value={String(run.total - run.completed)}>
          {run.deadline ? `due ${formatDay(run.deadline)}` : "no deadline set"}
        </Stat>
        <Stat
          label="Estimate"
          value={formatMinutes(data.total_estimate_minutes) || "0m"}
        >
          for all cases in this run
        </Stat>
        <Stat
          label="Time spent"
          value={
            data.total_time_spent_minutes === null
              ? "—"
              : formatMinutes(data.total_time_spent_minutes) || "0m"
          }
        >
          {data.can_see_everyones_time
            ? "logged with results"
            : "only your own time is shown"}
        </Stat>
      </div>

      <Card
        title="Status"
        subtitle={
          onStatus
            ? "Current status of each case. Select a status to see its cases."
            : "Current status of each case."
        }
      >
        <StackedStatusBar
          counts={data.status_counts}
          byId={byId}
          className="h-3"
        />
        <div className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-6">
          {list.map((s) => (
            <Stat
              key={s.id}
              label={s.name}
              swatch={s.color}
              value={String(count.get(s.id) ?? 0)}
              onClick={onStatus && (() => onStatus(s.id))}
            >
              {run.total
                ? `${Math.round((100 * (count.get(s.id) ?? 0)) / run.total)}% of cases`
                : "no cases"}
            </Stat>
          ))}
        </div>
      </Card>

      <Burndown data={data} download={runCsv(runId, "burndown")} />

      <div className="grid gap-5 lg:grid-cols-2">
        <SectionBreakdownCard
          data={data}
          byId={byId}
          list={list}
          download={runCsv(runId, "sections")}
        />
        <ChartCard
          title="Failure rate by suite"
          subtitle="Share of tested cases whose current status is Failed."
          empty={!data.failure_by_suite.length && "No case has a result yet."}
          download={runCsv(runId, "suites")}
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
                  <TH className="text-right">Tested</TH>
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

      <Workload data={data} download={runCsv(runId, "people")} />
      <RecentResults data={data} byId={byId} />
    </div>
  );
}

/** URL of a run dashboard card's CSV download. */
function runCsv(runId: string, card: string) {
  return `/api/v1/runs/${runId}/dashboard/export.csv?card=${card}`;
}

function SectionBreakdownCard({
  data,
  byId,
  list,
  download,
}: {
  data: RunDashboard;
  byId: Map<string, ResultStatus>;
  list: ResultStatus[];
  download: string;
}) {
  const rows = data.breakdown_by_section;
  const used = list.filter((s) =>
    rows.some((r) => r.counts.some((c) => c.status_id === s.id)),
  );
  return (
    <ChartCard
      title="Breakdown by section"
      subtitle="Status of the cases in each section."
      empty={!rows.length && "This run has no test cases."}
      download={download}
      chart={
        <ul className="max-h-72 space-y-2.5 overflow-y-auto">
          {rows.map((r) => (
            <li
              key={r.section_id}
              className="grid grid-cols-[minmax(6rem,14rem)_1fr_auto] items-center gap-3 text-sm"
            >
              <span
                className="truncate"
                title={`${r.suite_name} › ${r.section_name}`}
              >
                <span className="text-muted">{r.suite_name} › </span>
                {r.section_name}
              </span>
              <StackedStatusBar counts={r.counts} byId={byId} />
              <span className="text-right text-xs tabular-nums">{r.total}</span>
            </li>
          ))}
        </ul>
      }
      table={
        <Table>
          <THead>
            <tr>
              <TH>Section</TH>
              {used.map((s) => (
                <TH key={s.id} className="text-right">
                  {s.name}
                </TH>
              ))}
              <TH className="text-right">Total</TH>
            </tr>
          </THead>
          <tbody>
            {rows.map((r) => {
              const n = new Map(r.counts.map((c) => [c.status_id, c.count]));
              return (
                <TR key={r.section_id}>
                  <TD className="py-1.5">
                    <span className="text-muted">{r.suite_name} › </span>
                    {r.section_name}
                  </TD>
                  {used.map((s) => (
                    <TD key={s.id} className="py-1.5 text-right tabular-nums">
                      {n.get(s.id) ?? 0}
                    </TD>
                  ))}
                  <TD className="py-1.5 text-right font-medium tabular-nums">
                    {r.total}
                  </TD>
                </TR>
              );
            })}
          </tbody>
        </Table>
      }
    />
  );
}

function RecentResults({
  data,
  byId,
}: {
  data: RunDashboard;
  byId: Map<string, ResultStatus>;
}) {
  const { data: me } = useMe();
  const rows = data.recent_results;
  return (
    <Card title="Recent results" subtitle="The latest 30 results in this run.">
      {!rows.length ? (
        <p className="text-sm text-muted">No results yet.</p>
      ) : (
        <Table>
          <THead>
            <tr>
              <TH>Case</TH>
              <TH>Status</TH>
              <TH>By</TH>
              <TH className="text-right">When</TH>
            </tr>
          </THead>
          <tbody>
            {rows.map((r) => (
              <TR key={r.id}>
                <TD className="py-1.5">
                  <span className="mr-2 text-xs text-muted">{r.case_key}</span>
                  {r.title}
                </TD>
                <TD className="py-1.5">
                  <StatusPill status={byId.get(r.status_id)} />
                </TD>
                <TD className="py-1.5">{r.by_name ?? "—"}</TD>
                <TD
                  className="py-1.5 text-right text-xs whitespace-nowrap text-muted"
                  title={formatDateTime(r.at, me?.user.timezone)}
                >
                  {timeAgo(r.at)}
                </TD>
              </TR>
            ))}
          </tbody>
        </Table>
      )}
    </Card>
  );
}

/** The run's Details tab: who made it, its plan, how cases were chosen, lock state. */
export function RunDetailsView({
  projectId,
  runId,
}: {
  projectId: string;
  runId: string;
}) {
  const { data, isPending } = useRunDashboard(runId);
  const { data: me } = useMe();
  if (isPending) return <PageSpinner />;
  const d = data?.details;
  if (!d) {
    return (
      <p className="p-8 text-center text-sm text-muted">
        The details couldn't be loaded.
      </p>
    );
  }
  const tz = me?.user.timezone;
  const row = (label: string, value: React.ReactNode) => (
    <div className="grid grid-cols-[10rem_1fr] gap-4 border-b border-border py-3 text-sm last:border-0">
      <dt className="text-muted">{label}</dt>
      <dd className="min-w-0">{value}</dd>
    </div>
  );
  return (
    <div className="max-w-3xl p-5">
      <Card title="Details">
        <dl>
          {row(
            "Description",
            d.description ? (
              <span className="whitespace-pre-line">{d.description}</span>
            ) : (
              <span className="text-muted">None</span>
            ),
          )}
          {row(
            "Test plan",
            d.plan_id ? (
              <Link
                to={`/projects/${projectId}/plans/${d.plan_id}`}
                className="text-brand hover:underline"
              >
                <span className="mr-1.5 text-muted">{d.plan_key}</span>
                {d.plan_name}
              </Link>
            ) : (
              <span className="text-muted">Not part of a plan</span>
            ),
          )}
          {row("Cases chosen", d.selection_summary)}
          {row(
            "Created",
            <>
              {formatDateTime(d.created_at, tz)}
              {d.created_by_name && (
                <span className="text-muted"> by {d.created_by_name}</span>
              )}
            </>,
          )}
          {row(
            "Locked",
            d.is_locked ? (
              <>
                Yes
                {d.locked_at && `, ${formatDateTime(d.locked_at, tz)}`}
                {d.locked_by_name && (
                  <span className="text-muted"> by {d.locked_by_name}</span>
                )}
              </>
            ) : (
              "No"
            ),
          )}
        </dl>
      </Card>
    </div>
  );
}

function Burndown({
  data,
  download,
}: {
  data: RunDashboard;
  download: string;
}) {
  const [asTable, setAsTable] = useState(false);
  const points = data.burndown;
  const deadline = data.run.deadline;
  const hasIdeal = points.some((p) => p.ideal !== null);
  // The latest day with an actual count ("today") always gets a dot and its value, so a
  // one-day-old run still shows where it stands. Other days get dots only on short runs.
  const lastActual = points.reduce(
    (last, p, i) => (p.remaining !== null ? i : last),
    -1,
  );
  const showAllDots = points.length <= 14;
  const toggle = (
    <button
      type="button"
      className="text-xs font-medium text-brand hover:underline"
      onClick={() => setAsTable((v) => !v)}
    >
      {asTable ? "Show chart" : "Show as table"}
    </button>
  );
  return (
    <Card
      title="Burndown"
      subtitle={
        hasIdeal
          ? "Cases without a final result at the end of each day, against a straight line to the deadline."
          : "Cases without a final result at the end of each day. Set a deadline to see the ideal line."
      }
      action={
        <div className="flex items-center gap-2">
          {toggle}
          <CsvLink href={download} label="Burndown" />
        </div>
      }
    >
      {asTable ? (
        <BurndownTable points={points} />
      ) : (
        <div
          className="h-64"
          role="img"
          aria-label={`Burndown: ${points.filter((p) => p.remaining !== null).at(-1)?.remaining ?? 0} cases remaining`}
        >
          <ResponsiveContainer width="100%" height="100%">
            <LineChart
              data={points}
              margin={{ top: 8, right: 16, bottom: 0, left: -16 }}
            >
              <CartesianGrid
                vertical={false}
                stroke="var(--color-border)"
                strokeWidth={1}
              />
              <XAxis
                dataKey="date"
                tickFormatter={shortDay}
                tick={{ fill: "var(--color-muted)", fontSize: 11 }}
                tickLine={false}
                axisLine={{ stroke: "var(--color-border)" }}
                minTickGap={24}
              />
              <YAxis
                allowDecimals={false}
                domain={[0, Math.max(data.run.total, 1)]}
                tick={{ fill: "var(--color-muted)", fontSize: 11 }}
                tickLine={false}
                axisLine={false}
              />
              <Tooltip
                content={<BurndownTooltip />}
                cursor={{ stroke: "var(--color-muted)", strokeWidth: 1 }}
              />
              <Legend
                verticalAlign="top"
                align="right"
                height={28}
                iconType="plainline"
                wrapperStyle={{ fontSize: 12 }}
                formatter={(value) => (
                  <span style={{ color: "var(--color-muted)" }}>{value}</span>
                )}
              />
              {deadline && (
                <ReferenceLine
                  x={deadline}
                  stroke="var(--color-border)"
                  label={{
                    value: "Deadline",
                    position: "insideTopRight",
                    fill: "var(--color-muted)",
                    fontSize: 11,
                  }}
                />
              )}
              {hasIdeal && (
                <Line
                  name="Ideal"
                  dataKey="ideal"
                  stroke="var(--color-chart-ref)"
                  strokeWidth={1.5}
                  strokeDasharray="5 4"
                  dot={false}
                  activeDot={false}
                  isAnimationActive={false}
                />
              )}
              <Line
                name="Remaining"
                dataKey="remaining"
                stroke="var(--color-chart-1)"
                strokeWidth={2}
                dot={(props: { cx?: number; cy?: number; index?: number }) => {
                  const { cx, cy, index } = props;
                  if (
                    cx == null ||
                    cy == null ||
                    (!showAllDots && index !== lastActual)
                  )
                    return <g key={`dot-${index}`} />;
                  const last = index === lastActual;
                  return (
                    <g key={`dot-${index}`}>
                      <circle
                        cx={cx}
                        cy={cy}
                        r={last ? 4 : 3}
                        fill="var(--color-chart-1)"
                        stroke="var(--color-surface)"
                        strokeWidth={last ? 2 : 0}
                      />
                      {last && (
                        <text
                          x={cx}
                          y={cy - 10}
                          textAnchor={index === 0 ? "start" : "middle"}
                          fontSize={11}
                          fontWeight={600}
                          fill="var(--color-fg)"
                        >
                          {points[index!].remaining} left
                        </text>
                      )}
                    </g>
                  );
                }}
                activeDot={{
                  r: 5,
                  stroke: "var(--color-surface)",
                  strokeWidth: 2,
                }}
                connectNulls={false}
                isAnimationActive={false}
              />
            </LineChart>
          </ResponsiveContainer>
        </div>
      )}
    </Card>
  );
}

function BurndownTooltip({
  active,
  payload,
  label,
}: TooltipProps<number, string>) {
  if (!active || !payload?.length) return null;
  const point = payload[0].payload as BurndownPoint;
  return (
    <div className="rounded-md border border-border bg-surface px-3 py-2 text-xs shadow-md">
      <p className="mb-1 font-medium">{formatDay(String(label))}</p>
      <p className="flex items-center gap-2">
        <span className="h-0.5 w-3 bg-chart-1" aria-hidden />
        <span className="text-muted">Remaining</span>
        <span className="ml-auto pl-3 font-medium tabular-nums">
          {point.remaining ?? "—"}
        </span>
      </p>
      {point.ideal !== null && (
        <p className="flex items-center gap-2">
          <span
            className="h-0 w-3 border-t border-dashed border-chart-ref"
            aria-hidden
          />
          <span className="text-muted">Ideal</span>
          <span className="ml-auto pl-3 font-medium tabular-nums">
            {Math.round(point.ideal * 10) / 10}
          </span>
        </p>
      )}
    </div>
  );
}

function BurndownTable({ points }: { points: BurndownPoint[] }) {
  return (
    <div className="max-h-64 overflow-y-auto">
      <Table>
        <THead>
          <tr>
            <TH>Day</TH>
            <TH className="text-right">Remaining</TH>
            <TH className="text-right">Ideal</TH>
          </tr>
        </THead>
        <tbody>
          {points.map((p) => (
            <TR key={p.date}>
              <TD className="py-1.5">{formatDay(p.date)}</TD>
              <TD className="py-1.5 text-right tabular-nums">
                {p.remaining ?? "—"}
              </TD>
              <TD className="py-1.5 text-right tabular-nums">
                {p.ideal === null ? "—" : Math.round(p.ideal * 10) / 10}
              </TD>
            </TR>
          ))}
        </tbody>
      </Table>
    </div>
  );
}

function Workload({
  data,
  download,
}: {
  data: RunDashboard;
  download: string;
}) {
  const rows = data.workload;
  const most = Math.max(1, ...rows.map((r) => r.cases));
  return (
    <Card
      title="Workload"
      action={rows.length > 0 && <CsvLink href={download} label="Workload" />}
      subtitle={
        data.can_see_everyones_time
          ? "Assigned cases, progress, estimates and time logged per person."
          : "Assigned cases, progress and estimates per person. You see only your own time spent."
      }
    >
      {rows.length === 0 ? (
        <p className="text-sm text-muted">This run has no test cases.</p>
      ) : (
        <Table>
          <THead>
            <tr>
              <TH>Person</TH>
              <TH className="w-[40%]">Cases</TH>
              <TH className="text-right">Done</TH>
              <TH className="text-right">Estimate</TH>
              <TH className="text-right">Time spent</TH>
            </tr>
          </THead>
          <tbody>
            {rows.map((r) => (
              <TR key={r.user_id ?? "none"}>
                <TD className={r.user_id ? "font-medium" : "text-muted"}>
                  {r.name}
                </TD>
                <TD>
                  {r.cases > 0 ? (
                    <div
                      className="flex items-center gap-2"
                      title={`${r.completed} of ${r.cases} done`}
                    >
                      {/* Bar length = cases assigned; the filled part = cases with a final result. */}
                      <div
                        className="h-2 overflow-hidden rounded-full bg-surface-2"
                        style={{ width: `${(100 * r.cases) / most}%` }}
                      >
                        <div
                          className="h-full rounded-full bg-chart-1"
                          style={{ width: `${(100 * r.completed) / r.cases}%` }}
                        />
                      </div>
                      <span className="text-xs tabular-nums">{r.cases}</span>
                    </div>
                  ) : (
                    <span className="text-xs text-muted">none assigned</span>
                  )}
                </TD>
                <TD className="text-right tabular-nums">
                  {r.cases
                    ? `${Math.round((100 * r.completed) / r.cases)}%`
                    : "—"}
                </TD>
                <TD className="text-right tabular-nums">
                  {r.estimate_minutes ? formatMinutes(r.estimate_minutes) : "—"}
                </TD>
                <TD className="text-right tabular-nums">
                  {r.time_spent_minutes === null ? (
                    <span
                      className="inline-flex items-center gap-1 text-muted"
                      title={HIDDEN_TIME}
                      aria-label={HIDDEN_TIME}
                    >
                      <EyeOff className="size-3.5" /> hidden
                    </span>
                  ) : r.time_spent_minutes ? (
                    formatMinutes(r.time_spent_minutes)
                  ) : (
                    "—"
                  )}
                </TD>
              </TR>
            ))}
          </tbody>
        </Table>
      )}
    </Card>
  );
}
