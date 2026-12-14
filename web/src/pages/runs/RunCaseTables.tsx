import clsx from "clsx";
import {
  useEffect,
  useMemo,
  useState,
  type Dispatch,
  type ReactNode,
  type SetStateAction,
} from "react";

import { useAssignees, useCaseTypes } from "../../api/hooks";
import type { CaseSummary, Priority, Suite } from "../../api/types";
import { Pager, usePageSize } from "../../components/Pager";
import { Button } from "../../components/ui/Button";
import { Checkbox, Input, Select } from "../../components/ui/Input";
import { useRangeSelection } from "../../lib/useRangeSelection";
import { PRIORITIES, PriorityBadge } from "../cases/Priority";

/** Cases in the order the project shows them: suite, section, then position. */
export function caseOrder(suites: Suite[]) {
  const rank = new Map<string, number>();
  suites.forEach((suite, i) =>
    suite.sections.forEach((s, j) => rank.set(s.id, i * 10_000 + j)),
  );
  return (a: CaseSummary, b: CaseSummary) =>
    (rank.get(a.section_id) ?? 1e9) - (rank.get(b.section_id) ?? 1e9) ||
    a.position - b.position ||
    a.number - b.number;
}

function sectionNames(suites: Suite[]) {
  const names = new Map<string, string>();
  for (const suite of suites)
    for (const s of suite.sections) names.set(s.id, `${suite.name} › ${s.name}`);
  return names;
}

const toggle = <T,>(list: T[], item: T) =>
  list.includes(item) ? list.filter((x) => x !== item) : [...list, item];

function Chip({
  active,
  onClick,
  children,
}: {
  active: boolean;
  onClick: () => void;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      aria-pressed={active}
      onClick={onClick}
      className={clsx(
        "rounded-full border px-2.5 py-0.5 text-xs",
        active
          ? "border-brand bg-brand-soft text-brand"
          : "border-border hover:bg-surface-2",
      )}
    >
      {children}
    </button>
  );
}

/** One page of rows with a checkbox each: drag, shift-click and "select all matching". */
function SelectableTable({
  rows,
  selected,
  setSelected,
  columns,
  cells,
  label,
  tableLabel,
  pageKey,
  resetKey,
}: {
  rows: CaseSummary[];
  selected: Set<string>;
  setSelected: Dispatch<SetStateAction<Set<string>>>;
  columns: string[];
  cells: (c: CaseSummary) => ReactNode[];
  label: string;
  tableLabel: string;
  pageKey: string;
  resetKey: string;
}) {
  const [pageSize, setPageSize] = usePageSize(pageKey);
  const [page, setPage] = useState(0);
  useEffect(() => setPage(0), [resetKey]);
  const pages = Math.max(1, Math.ceil(rows.length / pageSize));
  const current = Math.min(page, pages - 1);
  const shown = rows.slice(current * pageSize, (current + 1) * pageSize);
  const shownIds = shown.map((c) => c.id);
  const { rowProps, cellProps, checkboxProps } = useRangeSelection(
    shownIds,
    selected,
    setSelected,
  );
  const pageAll = shown.length > 0 && shown.every((c) => selected.has(c.id));
  const pageSome = !pageAll && shown.some((c) => selected.has(c.id));
  const matchingAll = rows.length > 0 && rows.every((c) => selected.has(c.id));

  function setMany(ids: string[], on: boolean) {
    setSelected((prev) => {
      const next = new Set(prev);
      ids.forEach((id) => (on ? next.add(id) : next.delete(id)));
      return next;
    });
  }

  return (
    <div className="space-y-2">
      {pageAll && !matchingAll && rows.length > shown.length && (
        <p className="rounded-md bg-brand-soft px-3 py-1.5 text-sm">
          All {shown.length} on this page are selected.{" "}
          <button
            type="button"
            className="font-medium text-brand underline"
            onClick={() => setMany(rows.map((c) => c.id), true)}
          >
            Select all {rows.length.toLocaleString()} matching
          </button>
        </p>
      )}
      <div className="overflow-x-auto rounded-lg border border-border">
        <table className="w-full text-sm" aria-label={tableLabel}>
          <thead className="bg-surface-2 text-left text-xs text-muted">
            <tr>
              <th className="w-10 px-3 py-2">
                <Checkbox
                  aria-label="Select this page"
                  checked={pageAll}
                  ref={(el) => {
                    if (el) el.indeterminate = pageSome;
                  }}
                  onChange={() => setMany(shownIds, !pageAll)}
                />
              </th>
              {columns.map((c) => (
                <th key={c} className="px-2 py-2 font-medium">
                  {c}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {shown.map((c) => (
              <tr
                key={c.id}
                {...rowProps(c.id)}
                className={clsx(
                  "border-t border-border",
                  selected.has(c.id) && "bg-brand-soft/60",
                )}
              >
                <td className="cursor-pointer px-3 py-1.5" {...cellProps(c.id)}>
                  <Checkbox
                    aria-label={`Select ${c.key}`}
                    {...checkboxProps(c.id)}
                  />
                </td>
                {cells(c).map((cell, i) => (
                  <td key={i} className="px-2 py-1.5">
                    {cell}
                  </td>
                ))}
              </tr>
            ))}
            {!shown.length && (
              <tr>
                <td
                  colSpan={columns.length + 1}
                  className="px-3 py-6 text-center text-muted"
                >
                  No test cases match.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
      <Pager
        total={rows.length}
        page={current}
        pageSize={pageSize}
        onPage={setPage}
        onPageSize={setPageSize}
        label={label}
      />
      <p className="text-xs text-muted">
        Tip: press on a checkbox and drag up or down to tick many at once;
        shift-click ticks everything between two rows.
      </p>
    </div>
  );
}

/** Step 1, "Pick cases": the project's cases as a table; ticked means in the run. */
export function CasePickTable({
  cases,
  suites,
  value,
  onChange,
}: {
  cases: CaseSummary[];
  suites: Suite[];
  value: string[];
  onChange: (ids: string[]) => void;
}) {
  const types = useCaseTypes().data ?? [];
  const [selected, setSelected] = useState(() => new Set(value));
  useEffect(() => onChange([...selected]), [selected]); // eslint-disable-line react-hooks/exhaustive-deps
  const [q, setQ] = useState("");
  const [where, setWhere] = useState(""); // "", "suite:<id>" or "section:<id>"
  const [priorities, setPriorities] = useState<Priority[]>([]);
  const [typeIds, setTypeIds] = useState<string[]>([]);
  const names = useMemo(() => sectionNames(suites), [suites]);

  const rows = useMemo(() => {
    const term = q.trim().toLowerCase();
    const [kind, id] = where.split(":");
    const sectionsOfSuite =
      kind === "suite"
        ? new Set(suites.find((s) => s.id === id)?.sections.map((s) => s.id))
        : null;
    return cases
      .filter(
        (c) =>
          (!term ||
            c.title.toLowerCase().includes(term) ||
            c.key.toLowerCase().includes(term)) &&
          (!sectionsOfSuite || sectionsOfSuite.has(c.section_id)) &&
          (kind !== "section" || c.section_id === id) &&
          (!priorities.length || priorities.includes(c.priority)) &&
          (!typeIds.length || (c.type_id && typeIds.includes(c.type_id))),
      )
      .sort(caseOrder(suites));
  }, [cases, suites, q, where, priorities, typeIds]);

  return (
    <div className="space-y-3 rounded-lg border border-border p-3">
      <div className="flex flex-wrap items-center gap-2">
        <Input
          className="h-9 w-56"
          aria-label="Search cases"
          placeholder="Search title or key"
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
        <Select
          className="h-9 w-64"
          aria-label="Suite or section"
          value={where}
          onChange={(e) => setWhere(e.target.value)}
        >
          <option value="">All suites</option>
          {suites.map((suite) => [
            <option key={suite.id} value={`suite:${suite.id}`}>
              {suite.name}
            </option>,
            ...suite.sections.map((s) => (
              <option key={s.id} value={`section:${s.id}`}>
                {"   "}
                {s.name}
              </option>
            )),
          ])}
        </Select>
        <span className="ml-auto text-sm text-muted">
          <span className="font-semibold text-fg">{selected.size}</span> in the
          run
          {selected.size > 0 && (
            <button
              type="button"
              className="ml-2 text-brand underline"
              onClick={() => setSelected(new Set())}
            >
              Clear
            </button>
          )}
        </span>
      </div>
      <div className="flex flex-wrap items-center gap-1.5">
        <span className="mr-1 text-xs text-muted">Priority</span>
        {PRIORITIES.map((p) => (
          <Chip
            key={p.value}
            active={priorities.includes(p.value)}
            onClick={() => setPriorities((x) => toggle(x, p.value))}
          >
            {p.label}
          </Chip>
        ))}
        {!!types.length && (
          <span className="mr-1 ml-3 text-xs text-muted">Type</span>
        )}
        {types.map((t) => (
          <Chip
            key={t.id}
            active={typeIds.includes(t.id)}
            onClick={() => setTypeIds((x) => toggle(x, t.id))}
          >
            {t.name}
          </Chip>
        ))}
      </div>
      <SelectableTable
        rows={rows}
        selected={selected}
        setSelected={setSelected}
        tableLabel="Test cases to pick"
        label="cases"
        pageKey="run-wizard-pick"
        resetKey={`${q}|${where}|${priorities}|${typeIds}`}
        columns={["Key", "Title", "Suite › Section", "Priority", "Type"]}
        cells={(c) => [
          <span className="text-xs whitespace-nowrap text-muted">{c.key}</span>,
          <span className="line-clamp-1">{c.title}</span>,
          <span className="text-xs text-muted">{names.get(c.section_id)}</span>,
          <PriorityBadge priority={c.priority} />,
          <span className="text-xs text-muted">{c.type_name ?? ""}</span>,
        ]}
      />
    </div>
  );
}

/** Step 2, "Assign": who tests each case going into the run. */
export function AssignTable({
  projectId,
  cases,
  suites,
  assignments,
  onChange,
}: {
  projectId: string;
  cases: CaseSummary[];
  suites: Suite[];
  assignments: Record<string, string>;
  onChange: (next: Record<string, string>) => void;
}) {
  const people = useAssignees(projectId).data ?? [];
  const nameOf = useMemo(
    () => new Map(people.map((p) => [p.user_id, p.name])),
    [people],
  );
  const names = useMemo(() => sectionNames(suites), [suites]);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [q, setQ] = useState("");
  const [show, setShow] = useState(""); // "", "none" or a user id
  const ordered = useMemo(() => [...cases].sort(caseOrder(suites)), [cases, suites]);
  const rows = useMemo(() => {
    const term = q.trim().toLowerCase();
    return ordered.filter(
      (c) =>
        (!term ||
          c.title.toLowerCase().includes(term) ||
          c.key.toLowerCase().includes(term)) &&
        (!show ||
          (show === "none" ? !assignments[c.id] : assignments[c.id] === show)),
    );
  }, [ordered, q, show, assignments]);

  const counts = useMemo(() => {
    const out = new Map<string, number>();
    for (const c of cases) {
      const who = assignments[c.id] ?? "";
      out.set(who, (out.get(who) ?? 0) + 1);
    }
    return out;
  }, [cases, assignments]);

  function assign(ids: Iterable<string>, userId: string | null) {
    const next = { ...assignments };
    for (const id of ids) {
      if (userId) next[id] = userId;
      else delete next[id];
    }
    onChange(next);
  }

  return (
    <div className="space-y-3">
      <div
        className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm"
        aria-label="Cases per person"
      >
        {[...counts.entries()]
          .filter(([who]) => who)
          .sort((a, b) => b[1] - a[1])
          .map(([who, n]) => (
            <span key={who}>
              <span className="font-medium">{nameOf.get(who) ?? "Someone"}</span>{" "}
              <span className="text-muted">{n}</span>
            </span>
          ))}
        <span>
          <span className="font-medium">Unassigned</span>{" "}
          <span className="text-muted">{counts.get("") ?? 0}</span>
        </span>
      </div>
      <div className="flex flex-wrap items-center gap-2 rounded-lg border border-border bg-surface-2 p-2">
        <span className="text-sm">
          <span className="font-semibold">{selected.size}</span> selected
        </span>
        <Select
          className="h-8 w-56"
          aria-label="Assign selected to"
          disabled={!selected.size}
          value=""
          onChange={(e) => {
            assign(selected, e.target.value);
            setSelected(new Set());
          }}
        >
          <option value="" disabled>
            Assign selected to…
          </option>
          {people.map((p) => (
            <option key={p.user_id} value={p.user_id}>
              {p.name}
            </option>
          ))}
        </Select>
        <Button
          type="button"
          size="sm"
          variant="ghost"
          disabled={!selected.size}
          onClick={() => {
            assign(selected, null);
            setSelected(new Set());
          }}
        >
          Unassign
        </Button>
        <Select
          className="ml-auto h-8 w-60"
          aria-label="Assign all unassigned to"
          disabled={!(counts.get("") ?? 0)}
          value=""
          onChange={(e) =>
            assign(
              cases.filter((c) => !assignments[c.id]).map((c) => c.id),
              e.target.value,
            )
          }
        >
          <option value="" disabled>
            Assign all unassigned to…
          </option>
          {people.map((p) => (
            <option key={p.user_id} value={p.user_id}>
              {p.name}
            </option>
          ))}
        </Select>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Input
          className="h-9 w-56"
          aria-label="Search cases"
          placeholder="Search title or key"
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
        <Select
          className="h-9 w-56"
          aria-label="Show"
          value={show}
          onChange={(e) => setShow(e.target.value)}
        >
          <option value="">Everyone's cases</option>
          <option value="none">Unassigned</option>
          {people.map((p) => (
            <option key={p.user_id} value={p.user_id}>
              {p.name}
            </option>
          ))}
        </Select>
      </div>
      <SelectableTable
        rows={rows}
        selected={selected}
        setSelected={setSelected}
        tableLabel="Test cases to assign"
        label="cases"
        pageKey="run-wizard-assign"
        resetKey={`${q}|${show}`}
        columns={["Key", "Title", "Suite › Section", "Assignee"]}
        cells={(c) => [
          <span className="text-xs whitespace-nowrap text-muted">{c.key}</span>,
          <span className="line-clamp-1">{c.title}</span>,
          <span className="text-xs text-muted">{names.get(c.section_id)}</span>,
          assignments[c.id] ? (
            <span className="whitespace-nowrap">{nameOf.get(assignments[c.id])}</span>
          ) : (
            <span className="text-muted">Unassigned</span>
          ),
        ]}
      />
    </div>
  );
}
