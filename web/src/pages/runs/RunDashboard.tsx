import { EyeOff } from "lucide-react";
import { useState } from "react";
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

import { useRunDashboard, useStatusMap } from "../../api/hooks";
import type { BurndownPoint, RunDashboard } from "../../api/types";
import { PageSpinner } from "../../components/ui/Spinner";
import { Table, TD, TH, THead, TR } from "../../components/ui/Table";
import { formatDay, formatMinutes } from "../../lib/format";
import { StatusBar, StatusCounts } from "./Status";

const HIDDEN_TIME = "Hidden: seeing other people's time needs Dashboard › View";

/** Run dashboard: progress, burndown and workload per tester. */
export function RunDashboardView({ runId }: { runId: string }) {
  const { data, isPending, error } = useRunDashboard(runId);
  const { byId } = useStatusMap();
  if (isPending) return <PageSpinner />;
  if (error || !data) {
    return (
      <p className="p-8 text-center text-sm text-muted">
        The dashboard couldn't be loaded.
      </p>
    );
  }
  const { run } = data;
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

      <Card title="Status">
        <StatusBar run={run} byId={byId} className="h-3" />
        <div className="mt-3">
          <StatusCounts run={run} byId={byId} />
        </div>
      </Card>

      <Burndown data={data} />
      <Workload data={data} />
    </div>
  );
}

function Stat({
  label,
  value,
  children,
}: {
  label: string;
  value: string;
  children: React.ReactNode;
}) {
  return (
    <div className="rounded-lg border border-border bg-surface p-4">
      <p className="text-xs font-medium text-muted">{label}</p>
      <p className="mt-1 text-2xl font-semibold">{value}</p>
      <p className="mt-0.5 text-xs text-muted">{children}</p>
    </div>
  );
}

function Card({
  title,
  subtitle,
  action,
  children,
}: {
  title: string;
  subtitle?: string;
  action?: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <section className="rounded-lg border border-border bg-surface p-4">
      <div className="mb-3 flex items-start gap-3">
        <div className="mr-auto">
          <h2 className="text-sm font-semibold">{title}</h2>
          {subtitle && <p className="text-xs text-muted">{subtitle}</p>}
        </div>
        {action}
      </div>
      {children}
    </section>
  );
}

function shortDay(day: string) {
  const [y, m, d] = day.split("-").map(Number);
  return new Intl.DateTimeFormat(undefined, {
    month: "short",
    day: "numeric",
  }).format(new Date(y, m - 1, d));
}

function Burndown({ data }: { data: RunDashboard }) {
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
      action={toggle}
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

function Workload({ data }: { data: RunDashboard }) {
  const rows = data.workload;
  const most = Math.max(1, ...rows.map((r) => r.cases));
  return (
    <Card
      title="Workload"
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
