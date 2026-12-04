import clsx from "clsx";
import { ArrowDown, ArrowUp, LayoutGrid } from "lucide-react";
import { useState, type ReactNode } from "react";
import { Link } from "react-router";

import { useOverview } from "../api/hooks";
import type { Overview as OverviewData } from "../api/types";
import { Card, CsvLink, RangeToggle } from "../components/charts";
import { EmptyState } from "../components/ui/EmptyState";
import { PageSpinner } from "../components/ui/Spinner";
import { Table, TD, TH, THead, TR } from "../components/ui/Table";
import { formatDay, formatMinutes } from "../lib/format";
import { PageHeader } from "./PageHeader";

type ProjectRow = OverviewData["projects"][number];
type PersonRow = OverviewData["people"][number];
type Sort<K> = { key: K; desc: boolean };

function sorted<T, K extends keyof T>(rows: T[], sort: Sort<K>) {
  const dir = sort.desc ? -1 : 1;
  return [...rows].sort((a, b) => {
    const x = a[sort.key];
    const y = b[sort.key];
    if (x === y) return 0;
    if (x === null) return 1; // blanks last either way
    if (y === null) return -1;
    if (typeof x === "string" && typeof y === "string")
      return dir * x.localeCompare(y);
    return dir * (Number(x) - Number(y));
  });
}

/** A column header that sorts the table (click again to reverse). */
function SortTH<K extends string>({
  label,
  col,
  sort,
  setSort,
  numeric = true,
}: {
  label: string;
  col: K;
  sort: Sort<K>;
  setSort: (s: Sort<K>) => void;
  numeric?: boolean;
}) {
  const on = sort.key === col;
  const Icon = sort.desc ? ArrowDown : ArrowUp;
  return (
    <TH
      className={clsx(numeric && "text-right")}
      aria-sort={on ? (sort.desc ? "descending" : "ascending") : "none"}
    >
      <button
        type="button"
        className={clsx(
          "inline-flex items-center gap-1 hover:text-fg",
          on && "text-fg",
        )}
        onClick={() => setSort({ key: col, desc: on ? !sort.desc : numeric })}
      >
        {label}
        {on && <Icon className="size-3" aria-hidden />}
      </button>
    </TH>
  );
}

function Num({ children, muted }: { children: ReactNode; muted?: boolean }) {
  return (
    <TD className={clsx("py-2 text-right tabular-nums", muted && "text-muted")}>
      {children}
    </TD>
  );
}

/** The all-projects overview: every project you can see a dashboard for, side by side. */
export function Overview() {
  const [days, setDays] = useState(30);
  const { data, isPending, isFetching, error } = useOverview(days);

  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <PageHeader
        title="Overview"
        subtitle="Every project you can see a dashboard for, side by side, and each person's work across them."
        actions={
          <RangeToggle days={days} onChange={setDays} busy={isFetching} />
        }
      />
      {isPending ? (
        <PageSpinner />
      ) : error || !data ? (
        <p className="p-8 text-center text-sm text-muted">
          The overview couldn't be loaded.
        </p>
      ) : !data.projects.length ? (
        <EmptyState
          icon={LayoutGrid}
          title="No dashboards to compare"
          text="The overview covers projects where your role includes Dashboard › View. Ask an admin if you need it."
        />
      ) : (
        <>
          <Projects data={data} />
          <People data={data} />
        </>
      )}
    </div>
  );
}

function Projects({ data }: { data: OverviewData }) {
  const [sort, setSort] = useState<Sort<keyof ProjectRow>>({
    key: "name",
    desc: false,
  });
  const rows = sorted(data.projects, sort);
  const th = (label: string, col: keyof ProjectRow, numeric = true) => (
    <SortTH
      label={label}
      col={col}
      sort={sort}
      setSort={setSort}
      numeric={numeric}
    />
  );
  return (
    <Card
      title="Projects"
      subtitle={`Results since ${formatDay(data.since)}. Active runs are runs that aren't locked.`}
      action={
        <CsvLink
          href={`/api/v1/overview/export.csv?table=projects&days=${data.days}`}
          label="Projects"
        />
      }
    >
      <div className="overflow-x-auto">
        <Table>
          <THead>
            <tr>
              {th("Project", "name", false)}
              {th("Test cases", "cases")}
              {th("Automated", "percent_automated")}
              {th("Active runs", "active_runs")}
              {th("Overdue", "overdue_runs")}
              {th("Results", "results")}
              {th("Passed", "percent_passed")}
              {th("Failed", "failed")}
              {th("Open issues", "open_issues")}
            </tr>
          </THead>
          <tbody>
            {rows.map((p) => (
              <TR key={p.project_id}>
                <TD className="py-2">
                  <Link
                    to={`/projects/${p.project_id}`}
                    className="flex items-baseline gap-2 hover:underline"
                  >
                    <span className="text-xs text-muted">{p.key}</span>
                    <span className="font-medium">{p.name}</span>
                  </Link>
                </TD>
                <Num>{p.cases}</Num>
                <Num muted={!p.cases}>
                  {p.cases ? `${p.percent_automated}%` : "—"}
                </Num>
                <Num>{p.active_runs}</Num>
                <TD
                  className={clsx(
                    "py-2 text-right tabular-nums",
                    p.overdue_runs > 0 && "font-medium text-danger",
                  )}
                >
                  {p.overdue_runs}
                </TD>
                <Num>{p.results}</Num>
                <TD className="py-2 text-right">
                  {p.percent_passed === null ? (
                    <span className="text-muted">—</span>
                  ) : (
                    <span
                      className="inline-flex items-center gap-2"
                      title={`${p.passed} of ${p.results} results passed`}
                    >
                      <span
                        className="h-2 w-16 overflow-hidden rounded bg-surface-2"
                        aria-hidden
                      >
                        <span
                          className="block h-full rounded bg-chart-1"
                          style={{ width: `${p.percent_passed}%` }}
                        />
                      </span>
                      <span className="w-9 tabular-nums">
                        {p.percent_passed}%
                      </span>
                    </span>
                  )}
                </TD>
                <Num>{p.failed}</Num>
                <Num>{p.open_issues}</Num>
              </TR>
            ))}
          </tbody>
        </Table>
      </div>
    </Card>
  );
}

function People({ data }: { data: OverviewData }) {
  const [sort, setSort] = useState<Sort<keyof PersonRow>>({
    key: "remaining",
    desc: true,
  });
  const rows = sorted(data.people, sort);
  const th = (label: string, col: keyof PersonRow, numeric = true) => (
    <SortTH
      label={label}
      col={col}
      sort={sort}
      setSort={setSort}
      numeric={numeric}
    />
  );
  return (
    <Card
      title="People"
      subtitle="Results each person recorded in the period, and the cases still waiting for them in active runs."
      action={
        rows.length > 0 && (
          <CsvLink
            href={`/api/v1/overview/export.csv?table=people&days=${data.days}`}
            label="People"
          />
        )
      }
    >
      {!rows.length ? (
        <p className="py-6 text-center text-sm text-muted">
          No results and no assigned work in these projects.
        </p>
      ) : (
        <div className="overflow-x-auto">
          <Table>
            <THead>
              <tr>
                {th("Person", "name", false)}
                {th("Results", "results")}
                {th("Cases to do", "remaining")}
                {th("Estimate to do", "remaining_estimate_minutes")}
                {th("Projects", "projects")}
              </tr>
            </THead>
            <tbody>
              {rows.map((r) => (
                <TR key={r.user_id}>
                  <TD className="py-2 font-medium">{r.name}</TD>
                  <Num>{r.results}</Num>
                  <Num>{r.remaining}</Num>
                  <Num muted={!r.remaining_estimate_minutes}>
                    {r.remaining_estimate_minutes
                      ? formatMinutes(r.remaining_estimate_minutes)
                      : "—"}
                  </Num>
                  <Num>{r.projects}</Num>
                </TR>
              ))}
            </tbody>
          </Table>
        </div>
      )}
    </Card>
  );
}
