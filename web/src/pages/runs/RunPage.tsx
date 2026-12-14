import { useMutation, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import {
  ListFilter,
  Lock,
  MoreHorizontal,
  Pencil,
  Search,
  Trash2,
  Unlock,
  UserRound,
} from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";

import { api, errorText } from "../../api/client";
import {
  keys,
  useApplicableFields,
  useAssignees,
  useMe,
  useRun,
  useRunCases,
  useRunDashboard,
  useStatusMap,
} from "../../api/hooks";
import type { Run, SectionBreakdown } from "../../api/types";
import { Comments } from "../../components/Comments";
import { Pager, usePageSize } from "../../components/Pager";
import { Button } from "../../components/ui/Button";
import { EmptyState } from "../../components/ui/EmptyState";
import { Checkbox, Input, Select } from "../../components/ui/Input";
import {
  MenuContent,
  MenuItem,
  MenuRoot,
  MenuSeparator,
  MenuTrigger,
} from "../../components/ui/Menu";
import { Modal } from "../../components/ui/Modal";
import { PageSpinner, Spinner } from "../../components/ui/Spinner";
import { useToast } from "../../components/ui/Toast";
import { formatDay } from "../../lib/format";
import { can } from "../../lib/perms";
import { useRangeSelection } from "../../lib/useRangeSelection";
import { RunCasePanel } from "./RunCasePanel";
import { RunDashboardView, RunDetailsView } from "./RunDashboard";
import { RunReportButton } from "./RunReportButton";
import { RunWizard, type WizardMode } from "./RunWizard";
import { StatusBar, StatusCounts, StatusPill } from "./Status";

export function RunPage() {
  const { projectId = "", runId = "" } = useParams();
  const { data: me } = useMe();
  const runQuery = useRun(runId);
  const run = runQuery.data;
  const { list: statuses, byId } = useStatusMap();
  const [params, setParams] = useSearchParams();
  const openId = params.get("case");
  const tabParam = params.get("tab");
  const tab =
    tabParam === "dashboard" ||
    tabParam === "comments" ||
    tabParam === "details"
      ? tabParam
      : "cases";
  // Filters live in the URL so dashboard tiles and links can open a filtered list.
  const statusFilter = params.get("status") ?? "";
  const assigneeFilter = params.get("assignee") ?? "";
  const sectionFilter = params.get("section") ?? "";
  const mine = params.get("mine") === "1";
  const setFilter = (key: string, value: string) =>
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        if (value) next.set(key, value);
        else next.delete(key);
        return next;
      },
      { replace: true },
    );
  const setStatusFilter = (v: string) => setFilter("status", v);
  const setAssigneeFilter = (v: string) => setFilter("assignee", v);
  const setSectionFilter = (v: string) => setFilter("section", v);
  const setMine = (v: boolean) => setFilter("mine", v ? "1" : "");
  const dashboard = useRunDashboard(runId);
  const [search, setSearch] = useState("");
  const [q, setQ] = useState("");
  const [checked, setChecked] = useState<Set<string>>(new Set());
  const [wizard, setWizard] = useState<WizardMode | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const queryClient = useQueryClient();
  const toast = useToast();
  const navigate = useNavigate();

  useEffect(() => {
    const t = setTimeout(() => setQ(search.trim()), 250);
    return () => clearTimeout(t);
  }, [search]);

  const [pageSize, setPageSize] = usePageSize("run-cases", 100);
  const [page, setPage] = useState(0);
  const filterKey = `${statusFilter}|${assigneeFilter}|${sectionFilter}|${mine}|${q}`;
  // New filters: back to the first page, and nothing stays ticked that is no longer shown.
  useEffect(() => {
    setPage(0);
    setChecked(new Set());
  }, [filterKey]);
  const cases = useRunCases(runId, {
    status_id: statusFilter ? [statusFilter] : undefined,
    assignee_id: assigneeFilter || undefined,
    section_id: sectionFilter ? [sectionFilter] : undefined,
    mine,
    q: q || undefined,
    limit: pageSize,
    offset: page * pageSize,
  });
  const items = cases.data?.items ?? [];
  // Rule 4: testers record results only on their own cases; Test Run › Edit on any case.
  const editAll = !!me && can(me, projectId, "test_run.edit");
  const recordable = (c: { assignee_id: string | null }) =>
    editAll || c.assignee_id === me?.user.id;
  const itemById = new Map(items.map((c) => [c.id, c]));
  const range = useRangeSelection(
    items.map((c) => c.id),
    checked,
    setChecked,
    (id) => !runQuery.data?.is_locked && !!itemById.get(id) && recordable(itemById.get(id)!),
  );

  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: keys.run(runId) });
    queryClient.invalidateQueries({ queryKey: keys.runCases(runId) });
    queryClient.invalidateQueries({ queryKey: keys.runs(projectId) });
    queryClient.invalidateQueries({ queryKey: ["run-cases"] });
    queryClient.invalidateQueries({ queryKey: keys.myWork });
  };

  const lock = useMutation({
    mutationFn: (locked: boolean) =>
      api<Run>(`/runs/${runId}/${locked ? "lock" : "unlock"}`, {
        method: "POST",
      }),
    onSuccess: (r) => {
      queryClient.setQueryData(keys.run(runId), r);
      refresh();
      toast(r.is_locked ? `${r.key} locked` : `${r.key} unlocked`);
    },
    onError: (e) => toast(errorText(e), "error"),
  });
  const remove = useMutation({
    mutationFn: () => api(`/runs/${runId}`, { method: "DELETE" }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: keys.runs(projectId) });
      toast(`${run?.key} deleted`);
      navigate(`/projects/${projectId}/runs`);
    },
  });

  if (!me) return null;
  if (runQuery.isPending) return <PageSpinner />;
  if (!run) {
    return (
      <EmptyState
        icon={ListFilter}
        title="This test run can't be shown"
        text="It may have been deleted, or you may not have access."
      />
    );
  }

  const canEdit = can(me, projectId, "test_run.edit");
  const canDelete = can(me, projectId, "test_run.delete");
  const needToKnow = !can(me, projectId, "test_case.view");
  const mayRecord = recordable;
  const project = me.projects.find((p) => p.id === projectId);
  const open = (id: string | null) =>
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        if (id) next.set("case", id);
        else next.delete("case");
        return next;
      },
      { replace: true },
    );
  const setTab = (
    t: "cases" | "dashboard" | "details" | "comments",
    status?: string,
  ) =>
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        next.delete("case");
        if (status !== undefined) {
          // A dashboard tile: show just that status.
          for (const k of ["status", "assignee", "section", "mine"])
            next.delete(k);
          if (status) next.set("status", status);
        }
        if (t !== "cases") next.set("tab", t);
        else next.delete("tab");
        return next;
      },
      { replace: true },
    );
  const pickable = items.filter(mayRecord);
  const allChecked = pickable.length > 0 && pickable.every((c) => checked.has(c.id));

  async function openSelection() {
    const ids: string[] = [];
    for (let offset = 0; ; offset += 1000) {
      const page = await api<{ items: { case_id: string }[]; total: number }>(
        `/runs/${runId}/cases?limit=1000&offset=${offset}`,
      );
      ids.push(...page.items.map((c) => c.case_id));
      if (ids.length >= page.total || !page.items.length) break;
    }
    setWizard({ kind: "selection", run: run!, caseIds: ids });
  }

  return (
    <div className="-mx-6 -my-6 flex h-[calc(100%+3rem)] min-h-0">
      <section className="flex min-w-0 flex-1 flex-col">
        <div className="border-b border-border bg-surface px-5 py-4">
          <nav className="mb-1 flex items-center gap-1.5 text-xs text-muted">
            <Link
              to={`/projects/${projectId}`}
              className="hover:text-fg hover:underline"
            >
              {project?.name}
            </Link>
            <span aria-hidden>›</span>
            <Link
              to={`/projects/${projectId}/runs`}
              className="hover:text-fg hover:underline"
            >
              Test runs
            </Link>
          </nav>
          <div className="flex flex-wrap items-start gap-3">
            <div className="mr-auto min-w-0">
              <h1 className="text-xl font-semibold">
                <span className="text-muted">{run.key}</span> {run.name}
              </h1>
              <p className="mt-0.5 text-xs text-muted">
                {run.total} case{run.total === 1 ? "" : "s"}
                {run.deadline ? ` · due ${formatDay(run.deadline)}` : ""}
                {run.is_locked
                  ? ` · locked by ${run.locked_by_name ?? "someone"}`
                  : ""}
              </p>
            </div>
            {can(me, projectId, "report.view") && (
              <RunReportButton runId={run.id} />
            )}
            {canEdit && (
              <Button
                variant="secondary"
                loading={lock.isPending}
                onClick={() => lock.mutate(!run.is_locked)}
              >
                {run.is_locked ? (
                  <Unlock className="size-4" />
                ) : (
                  <Lock className="size-4" />
                )}
                {run.is_locked ? "Unlock" : "Lock"}
              </Button>
            )}
            {(canEdit || canDelete) && (
              <MenuRoot>
                <MenuTrigger asChild>
                  <Button variant="secondary" aria-label="More actions">
                    <MoreHorizontal className="size-4" />
                  </Button>
                </MenuTrigger>
                <MenuContent>
                  {canEdit && (
                    <>
                      <MenuItem
                        onSelect={() => setWizard({ kind: "details", run })}
                      >
                        <Pencil className="size-4" /> Edit name, description,
                        deadline
                      </MenuItem>
                      <MenuItem onSelect={() => void openSelection()}>
                        <ListFilter className="size-4" /> Change selection
                      </MenuItem>
                    </>
                  )}
                  {canEdit && canDelete && <MenuSeparator />}
                  {canDelete && (
                    <MenuItem danger onSelect={() => setConfirmDelete(true)}>
                      <Trash2 className="size-4" /> Delete test run
                    </MenuItem>
                  )}
                </MenuContent>
              </MenuRoot>
            )}
          </div>
          <div className="mt-3 flex items-center gap-4">
            <StatusBar run={run} byId={byId} className="h-2.5 flex-1" />
            <span className="text-sm whitespace-nowrap">
              <span className="font-semibold">{run.percent_complete}%</span>{" "}
              <span className="text-muted">complete</span>
            </span>
          </div>
          <div className="mt-2">
            <StatusCounts run={run} byId={byId} />
          </div>
          {run.description && (
            <p className="mt-2 text-sm whitespace-pre-line text-muted">
              {run.description}
            </p>
          )}
          {run.is_locked && (
            <p className="mt-3 flex items-center gap-2 rounded-md bg-surface-2 px-3 py-2 text-sm">
              <Lock className="size-4 text-muted" /> This run is locked:
              results, assignments and the selection can't change until it's
              unlocked.
            </p>
          )}
        </div>

        <div
          role="tablist"
          aria-label="Run views"
          className="flex gap-1 border-b border-border bg-surface px-5"
        >
          {(["cases", "dashboard", "details", "comments"] as const).map((t) => (
            <button
              key={t}
              type="button"
              role="tab"
              aria-selected={tab === t}
              onClick={() => setTab(t)}
              className={clsx(
                "-mb-px border-b-2 px-3 py-2 text-sm font-medium capitalize",
                tab === t
                  ? "border-brand text-fg"
                  : "border-transparent text-muted hover:text-fg",
              )}
            >
              {t}
            </button>
          ))}
        </div>

        {tab === "dashboard" ? (
          <div className="min-h-0 flex-1 overflow-y-auto bg-bg">
            <RunDashboardView
              runId={runId}
              onStatus={(statusId) => setTab("cases", statusId)}
            />
          </div>
        ) : tab === "details" ? (
          <div className="min-h-0 flex-1 overflow-y-auto bg-bg">
            <RunDetailsView projectId={projectId} runId={runId} />
          </div>
        ) : tab === "comments" ? (
          <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">
            <div className="max-w-3xl">
              <Comments projectId={projectId} ownerType="run" ownerId={runId} />
            </div>
          </div>
        ) : (
          <>
            <div className="flex flex-wrap items-center gap-2 border-b border-border px-5 py-2">
              <div className="relative w-56">
                <Search className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted" />
                <Input
                  aria-label="Search cases in this run"
                  className="h-9 pl-8"
                  placeholder="Search title or key"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                />
              </div>
              <div className="w-36">
                <Select
                  aria-label="Filter by status"
                  className="h-9"
                  value={statusFilter}
                  onChange={(e) => setStatusFilter(e.target.value)}
                >
                  <option value="">Any status</option>
                  {statuses.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name}
                    </option>
                  ))}
                </Select>
              </div>
              <div className="w-52">
                <Select
                  aria-label="Filter by section"
                  className="h-9"
                  value={sectionFilter}
                  onChange={(e) => setSectionFilter(e.target.value)}
                >
                  <option value="">Any section</option>
                  {sectionGroups(dashboard.data?.breakdown_by_section).map(
                    ([suite, sections]) => (
                      <optgroup key={suite} label={suite}>
                        {sections.map((s) => (
                          <option key={s.section_id} value={s.section_id}>
                            {s.section_name} ({s.total})
                          </option>
                        ))}
                      </optgroup>
                    ),
                  )}
                </Select>
              </div>
              {!needToKnow && (
                <>
                  <AssigneeSelect
                    projectId={projectId}
                    value={assigneeFilter}
                    onChange={setAssigneeFilter}
                  />
                  <label className="ml-1 flex items-center gap-2 text-sm">
                    <Checkbox
                      checked={mine}
                      onChange={(e) => setMine(e.target.checked)}
                    />{" "}
                    Assigned to me
                  </label>
                </>
              )}
              <span className="ml-auto text-xs text-muted">
                {cases.isFetching ? (
                  <Spinner className="size-3.5" />
                ) : (
                  `${cases.data?.total ?? 0} match`
                )}
              </span>
            </div>
            {needToKnow ? (
              <p className="border-b border-border bg-surface-2 px-5 py-2 text-xs text-muted">
                Showing only the test cases assigned to you.
              </p>
            ) : (
              !canEdit &&
              !run.is_locked && (
                <p className="border-b border-border bg-surface-2 px-5 py-2 text-xs text-muted">
                  You can record results on the test cases assigned to you. Others&apos; cases are shown for reference.
                </p>
              )
            )}

            {/* The bar's space is kept while nothing is ticked, so the rows don't jump down
                under the pointer when a drag ticks the first one. */}
            {checked.size === 0 && !run.is_locked && pickable.length > 0 && (
              <div className="flex min-h-[49px] items-center border-b border-border px-5 py-2 text-xs text-muted">
                Tick cases to assign them or record a result. Drag across the boxes to tick many, or
                Shift-click to tick a range.
              </div>
            )}
            {checked.size > 0 && !run.is_locked && (
              <BulkBar
                projectId={projectId}
                runId={runId}
                ids={[...checked]}
                canAssign={canEdit}
                onDone={() => setChecked(new Set())}
                onChanged={refresh}
              />
            )}

            <div className="min-h-0 flex-1 overflow-y-auto">
              {items.length === 0 && !cases.isPending ? (
                <p className="p-8 text-center text-sm text-muted">
                  No test cases match.
                </p>
              ) : (
                <table className="w-full text-sm">
                  <thead className="sticky top-0 z-[1] bg-surface-2 text-left text-xs text-muted">
                    <tr>
                      <th className="w-10 px-3 py-2">
                        <Checkbox
                          aria-label="Select all on this page"
                          checked={allChecked}
                          disabled={run.is_locked || pickable.length === 0}
                          onChange={() =>
                            setChecked(
                              allChecked
                                ? new Set()
                                : new Set(pickable.map((c) => c.id)),
                            )
                          }
                        />
                      </th>
                      <th className="w-20 py-2 font-medium">Key</th>
                      <th className="py-2 font-medium">Title</th>
                      <th className="w-40 py-2 font-medium">Assignee</th>
                      <th className="w-32 py-2 pr-4 font-medium">Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {items.map((c) => (
                      <tr
                        key={c.id}
                        {...range.rowProps(c.id)}
                        onClick={() => open(c.id)}
                        className={clsx(
                          "cursor-pointer border-t border-border hover:bg-surface-2",
                          openId === c.id && "bg-brand-soft/60",
                        )}
                      >
                        <td className="cursor-pointer px-3 py-2" {...range.cellProps(c.id)}>
                          <Checkbox
                            aria-label={`Select ${c.key}`}
                            title={mayRecord(c) ? undefined : `Assigned to ${c.assignee_name ?? "nobody"}: only they or a Lead can record results`}
                            {...range.checkboxProps(c.id)}
                          />
                        </td>
                        <td className="py-2 font-medium whitespace-nowrap text-muted">
                          {c.key}
                        </td>
                        <td className="py-2 pr-3">
                          <span className="line-clamp-1">{c.title}</span>
                          <span className="text-xs text-muted">
                            {c.suite_name} › {c.section_name}
                            {c.version_no < c.latest_version_no
                              ? ` · runs v${c.version_no} (case is now v${c.latest_version_no})`
                              : ""}
                          </span>
                        </td>
                        <td className="py-2 text-muted">
                          {c.assignee_name ?? "—"}
                        </td>
                        <td className="py-2 pr-4">
                          <StatusPill status={byId.get(c.status_id)} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
            {(cases.data?.total ?? 0) > 0 && (
              <div className="border-t border-border px-5 py-2">
                <Pager
                  total={cases.data?.total ?? 0}
                  page={page}
                  pageSize={pageSize}
                  onPage={setPage}
                  onPageSize={setPageSize}
                />
              </div>
            )}
          </>
        )}
      </section>

      {openId && tab === "cases" && (
        <aside className="w-[40rem] max-w-[50%] shrink-0 border-l border-border bg-surface">
          <RunCasePanel
            key={openId}
            runCaseId={openId}
            projectId={projectId}
            onClose={() => open(null)}
          />
        </aside>
      )}

      {wizard && (
        <RunWizard
          projectId={projectId}
          mode={wizard}
          onClose={() => setWizard(null)}
          onSaved={() => {
            setWizard(null);
            refresh();
          }}
        />
      )}
      <Modal
        open={confirmDelete}
        onOpenChange={setConfirmDelete}
        title={`Delete ${run.key}?`}
        footer={
          <>
            <Button variant="secondary" onClick={() => setConfirmDelete(false)}>
              Cancel
            </Button>
            <Button
              variant="danger"
              loading={remove.isPending}
              onClick={() => remove.mutate()}
            >
              Delete test run
            </Button>
          </>
        }
      >
        {remove.error && (
          <p className="mb-2 text-sm text-danger">{errorText(remove.error)}</p>
        )}
        <p className="text-sm">
          The run and its results go to the recycle bin. Test cases aren't
          affected.
        </p>
      </Modal>
    </div>
  );
}

function AssigneeSelect({
  projectId,
  value,
  onChange,
}: {
  projectId: string;
  value: string;
  onChange: (v: string) => void;
}) {
  const { data = [] } = useAssignees(projectId);
  return (
    <div className="w-44">
      <Select
        aria-label="Filter by assignee"
        className="h-9"
        value={value}
        onChange={(e) => onChange(e.target.value)}
      >
        <option value="">Anyone</option>
        <option value="none">Unassigned</option>
        {data.map((a) => (
          <option key={a.user_id} value={a.user_id}>
            {a.name}
          </option>
        ))}
      </Select>
    </div>
  );
}

function BulkBar({
  projectId,
  runId,
  ids,
  canAssign,
  onDone,
  onChanged,
}: {
  projectId: string;
  runId: string;
  ids: string[];
  canAssign: boolean;
  onDone: () => void;
  onChanged: () => void;
}) {
  const { list: statuses } = useStatusMap();
  const { data: people = [] } = useAssignees(projectId);
  const requiredResultFields = useApplicableFields("result", projectId).filter(
    (f) => f.required,
  );
  const toast = useToast();
  const queryClient = useQueryClient();
  const [assignee, setAssignee] = useState("");
  const [statusId, setStatusId] = useState("");

  const assign = useMutation({
    mutationFn: () =>
      api<{ count: number }>(`/runs/${runId}/assign`, {
        method: "POST",
        body: {
          run_case_ids: ids,
          assignee_id: assignee === "none" ? null : assignee,
        },
      }),
    onSuccess: (r) => {
      toast(
        `${r.count} case${r.count === 1 ? "" : "s"} ${assignee === "none" ? "unassigned" : `assigned to ${people.find((p) => p.user_id === assignee)?.name}`}`,
      );
      setAssignee("");
      onChanged();
      onDone();
    },
    onError: (e) => toast(errorText(e), "error"),
  });
  const result = useMutation({
    mutationFn: () =>
      api<{ count: number }>(`/runs/${runId}/results/bulk`, {
        method: "POST",
        body: { run_case_ids: ids, status_id: statusId },
      }),
    onSuccess: (r) => {
      toast(
        `${statuses.find((s) => s.id === statusId)?.name} recorded for ${r.count} case${r.count === 1 ? "" : "s"}`,
      );
      setStatusId("");
      onChanged();
      queryClient.invalidateQueries({ queryKey: keys.cases(projectId) });
      onDone();
    },
    onError: (e) => toast(errorText(e), "error"),
  });

  return (
    <div className="flex flex-wrap items-center gap-3 border-b border-border bg-brand-soft/50 px-5 py-2 text-sm">
      <span className="font-medium">{ids.length} selected</span>
      {canAssign && (
        <span className="flex items-center gap-1.5">
          <UserRound className="size-4 text-muted" />
          <Select
            aria-label="Assign to"
            className="h-8 w-44"
            value={assignee}
            onChange={(e) => setAssignee(e.target.value)}
          >
            <option value="">Assign to…</option>
            <option value="none">Nobody</option>
            {people.map((p) => (
              <option key={p.user_id} value={p.user_id}>
                {p.name}
              </option>
            ))}
          </Select>
          <Button
            size="sm"
            disabled={!assignee}
            loading={assign.isPending}
            onClick={() => assign.mutate()}
          >
            Assign
          </Button>
        </span>
      )}
      <span className="flex items-center gap-1.5">
        <Select
          aria-label="Set result"
          className="h-8 w-40"
          value={statusId}
          onChange={(e) => setStatusId(e.target.value)}
        >
          <option value="">Set result…</option>
          {statuses
            .filter((s) => s.system_key !== "untested")
            .map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
        </Select>
        <Button
          size="sm"
          disabled={!statusId}
          loading={result.isPending}
          onClick={() => result.mutate()}
        >
          Record
        </Button>
        {requiredResultFields.length > 0 && (
          <span className="text-xs text-muted">
            Skips {requiredResultFields.map((f) => f.name).join(", ")}
          </span>
        )}
      </span>
      <button
        type="button"
        className="ml-auto text-muted hover:text-fg hover:underline"
        onClick={onDone}
      >
        Clear selection
      </button>
    </div>
  );
}

/** Sections in this run, grouped by suite (in the dashboard's order). */
function sectionGroups(rows: SectionBreakdown[] | undefined) {
  const groups = new Map<string, SectionBreakdown[]>();
  for (const r of rows ?? []) {
    const list = groups.get(r.suite_name) ?? [];
    list.push(r);
    groups.set(r.suite_name, list);
  }
  return [...groups.entries()];
}
