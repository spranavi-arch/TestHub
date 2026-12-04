import { useMutation, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import {
  ArrowDown,
  ArrowUp,
  Bug,
  MoreHorizontal,
  Pencil,
  Plus,
  Trash2,
} from "lucide-react";
import { useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";

import { api, errorText } from "../../api/client";
import {
  keys,
  useIssue,
  useIssues,
  useMe,
  useProjectPeople,
  useStatusMap,
  type IssueQuery,
} from "../../api/hooks";
import type { IssueDetail, IssueEvent, IssueStatus } from "../../api/types";
import { RichTextView } from "../../components/RichText";
import { Comments } from "../../components/Comments";
import { Files } from "../../components/Files";
import { Button } from "../../components/ui/Button";
import { Drawer } from "../../components/ui/Drawer";
import { EmptyState } from "../../components/ui/EmptyState";
import { Checkbox, Input, Select } from "../../components/ui/Input";
import {
  MenuContent,
  MenuItem,
  MenuRoot,
  MenuTrigger,
} from "../../components/ui/Menu";
import { Modal } from "../../components/ui/Modal";
import { PageSpinner } from "../../components/ui/Spinner";
import { Table, TD, TH, THead, TR } from "../../components/ui/Table";
import { useToast } from "../../components/ui/Toast";
import { formatDateTime, formatDay, formatMinutes } from "../../lib/format";
import { can } from "../../lib/perms";
import { PRIORITIES, PriorityBadge } from "../cases/Priority";
import { PageHeader } from "../PageHeader";
import { StatusPill } from "../runs/Status";
import {
  ISSUE_FILES,
  ISSUE_STATUSES,
  IssueFormModal,
  IssueStatusBadge,
  TransitionModal,
  issueStatusLabel,
} from "./IssueParts";

type Sort = NonNullable<IssueQuery["sort"]>;
const OPEN: IssueStatus[] = ["new", "in_progress", "blocked"];

export function IssuesPage() {
  const { projectId = "" } = useParams();
  const { data: me } = useMe();
  const [params, setParams] = useSearchParams();
  const openId = params.get("issue");
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("open");
  const [priority, setPriority] = useState("");
  const [assignee, setAssignee] = useState("");
  const [reporter, setReporter] = useState("");
  const [sort, setSort] = useState<Sort>("key");
  const [direction, setDirection] = useState<"asc" | "desc">("desc");
  const [creating, setCreating] = useState(false);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const { data: members = [] } = useProjectPeople(projectId);

  const query: IssueQuery = {
    q: q.trim() || undefined,
    status:
      status === "open" ? OPEN : status ? [status as IssueStatus] : undefined,
    priority: priority ? [priority] : undefined,
    assignee_id: assignee || undefined,
    reporter_id: reporter || undefined,
    sort,
    direction,
  };
  const issues = useIssues(projectId, query);

  if (!me) return null;
  const project = me.projects.find((p) => p.id === projectId);
  const canEdit = can(me, projectId, "issue.edit");
  const canDelete = can(me, projectId, "issue.delete");
  const items = issues.data?.items ?? [];
  const picked = items.filter((i) => selected.has(i.id));
  const allPicked = items.length > 0 && picked.length === items.length;
  const toggle = (id: string) =>
    setSelected((s) => {
      const next = new Set(s);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  const showTime = items.some(
    (i) => i.estimate_minutes !== null || i.time_spent_minutes !== null,
  );
  const open = (id: string | null) =>
    setParams(id ? { issue: id } : {}, { replace: true });
  const sortBy = (s: Sort) => {
    if (s === sort) setDirection(direction === "asc" ? "desc" : "asc");
    else {
      setSort(s);
      setDirection(s === "key" ? "desc" : "asc");
    }
  };
  const filtered =
    !!q.trim() || status !== "open" || !!priority || !!assignee || !!reporter;

  return (
    <div>
      <PageHeader
        crumbs={[
          { label: project?.name ?? "Project", to: `/projects/${projectId}` },
          { label: "Issues" },
        ]}
        title="Issues"
        subtitle="Bugs found while testing. Add one from a failed result, or here."
        actions={
          canEdit && (
            <Button onClick={() => setCreating(true)}>
              <Plus className="size-4" /> New issue
            </Button>
          )
        }
      />
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <Input
          aria-label="Search issues"
          placeholder="Search title, description or key"
          className="w-64"
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
        <Select
          aria-label="Status"
          className="w-40"
          value={status}
          onChange={(e) => setStatus(e.target.value)}
        >
          <option value="open">Open issues</option>
          <option value="">Any status</option>
          {ISSUE_STATUSES.map((s) => (
            <option key={s.value} value={s.value}>
              {s.label}
            </option>
          ))}
        </Select>
        <Select
          aria-label="Priority"
          className="w-36"
          value={priority}
          onChange={(e) => setPriority(e.target.value)}
        >
          <option value="">Any priority</option>
          {PRIORITIES.map((p) => (
            <option key={p.value} value={p.value}>
              {p.label}
            </option>
          ))}
        </Select>
        <Select
          aria-label="Assignee"
          className="w-40"
          value={assignee}
          onChange={(e) => setAssignee(e.target.value)}
        >
          <option value="">Any assignee</option>
          <option value="none">Unassigned</option>
          {members.map((m) => (
            <option key={m.user_id} value={m.user_id}>
              {m.name}
            </option>
          ))}
        </Select>
        <Select
          aria-label="Reporter"
          className="w-40"
          value={reporter}
          onChange={(e) => setReporter(e.target.value)}
        >
          <option value="">Any reporter</option>
          {members.map((m) => (
            <option key={m.user_id} value={m.user_id}>
              {m.name}
            </option>
          ))}
        </Select>
        {issues.data && (
          <span className="ml-auto text-sm text-muted">
            {issues.data.total} issue{issues.data.total === 1 ? "" : "s"}
          </span>
        )}
      </div>

      {issues.isPending ? (
        <PageSpinner />
      ) : !issues.data?.items.length ? (
        <EmptyState
          icon={Bug}
          title={filtered ? "No issues match" : "No open issues"}
          text={
            filtered
              ? "Try another filter or search."
              : "When a test fails, use “Add issue” on its result to report the bug here."
          }
        />
      ) : (
        <>
          {picked.length > 0 && (
            <IssueBulkBar
              projectId={projectId}
              ids={picked.map((i) => i.id)}
              onDone={() => setSelected(new Set())}
            />
          )}
          <Table>
            <THead>
              <tr>
                {canDelete && (
                  <TH className="w-8">
                    <Checkbox
                      aria-label="Select all issues on this page"
                      checked={allPicked}
                      onChange={() =>
                        setSelected(
                          allPicked
                            ? new Set()
                            : new Set(items.map((i) => i.id)),
                        )
                      }
                    />
                  </TH>
                )}
                <SortTH
                  label="Key"
                  by="key"
                  className="w-24"
                  {...{ sort, direction, sortBy }}
                />
                <SortTH
                  label="Title"
                  by="title"
                  {...{ sort, direction, sortBy }}
                />
                <TH className="w-32">Status</TH>
                <SortTH
                  label="Priority"
                  by="priority"
                  className="w-28"
                  {...{ sort, direction, sortBy }}
                />
                <TH className="w-40">Assignee</TH>
                <SortTH
                  label="Due"
                  by="due_date"
                  className="w-28"
                  {...{ sort, direction, sortBy }}
                />
                {showTime && (
                  <TH className="w-32 text-right">Estimate / spent</TH>
                )}
                <TH className="w-20 text-right">Results</TH>
              </tr>
            </THead>
            <tbody>
              {issues.data.items.map((issue) => (
                <TR
                  key={issue.id}
                  className={clsx(
                    "cursor-pointer hover:bg-surface-2",
                    openId === issue.id && "bg-brand-soft/40",
                  )}
                  onClick={() => open(issue.id)}
                >
                  {canDelete && (
                    <TD onClick={(e) => e.stopPropagation()}>
                      <Checkbox
                        aria-label={`Select ${issue.key}`}
                        checked={selected.has(issue.id)}
                        onChange={() => toggle(issue.id)}
                      />
                    </TD>
                  )}
                  <TD className="font-medium whitespace-nowrap text-muted">
                    {issue.key}
                  </TD>
                  <TD>
                    <button
                      type="button"
                      className="text-left font-medium hover:underline"
                      onClick={(e) => {
                        e.stopPropagation();
                        open(issue.id);
                      }}
                    >
                      {issue.title}
                    </button>
                    <p className="text-xs text-muted">
                      Reported by {issue.reporter_name ?? "a former member"}
                    </p>
                  </TD>
                  <TD>
                    <IssueStatusBadge status={issue.status} />
                  </TD>
                  <TD>
                    <PriorityBadge priority={issue.priority} />
                  </TD>
                  <TD className="text-sm">
                    {issue.assignee_name ?? (
                      <span className="text-muted">—</span>
                    )}
                  </TD>
                  <TD className="text-sm whitespace-nowrap">
                    {issue.due_date ? (
                      formatDay(issue.due_date)
                    ) : (
                      <span className="text-muted">—</span>
                    )}
                  </TD>
                  {showTime && (
                    <TD className="text-right text-sm whitespace-nowrap tabular-nums">
                      {formatMinutes(issue.estimate_minutes) || "—"}
                      <span className="text-muted"> / </span>
                      {formatMinutes(issue.time_spent_minutes) || "—"}
                    </TD>
                  )}
                  <TD className="text-right tabular-nums">
                    {issue.result_count}
                  </TD>
                </TR>
              ))}
            </tbody>
          </Table>
        </>
      )}

      {openId && (
        <IssuePanel
          projectId={projectId}
          issueId={openId}
          canEdit={canEdit}
          canDelete={can(me, projectId, "issue.delete")}
          canSeeRuns={can(me, projectId, "test_run.view")}
          onClose={() => open(null)}
        />
      )}
      {creating && (
        <IssueFormModal
          projectId={projectId}
          onClose={() => setCreating(false)}
          onSaved={(saved) => {
            setCreating(false);
            open(saved.id);
          }}
        />
      )}
    </div>
  );
}

function SortTH({
  label,
  by,
  sort,
  direction,
  sortBy,
  className,
}: {
  label: string;
  by: Sort;
  sort: Sort;
  direction: "asc" | "desc";
  sortBy: (s: Sort) => void;
  className?: string;
}) {
  const active = sort === by;
  const Icon = direction === "asc" ? ArrowUp : ArrowDown;
  return (
    <TH
      className={className}
      aria-sort={
        active ? (direction === "asc" ? "ascending" : "descending") : "none"
      }
    >
      <button
        type="button"
        onClick={() => sortBy(by)}
        className="inline-flex items-center gap-1 hover:text-fg"
      >
        {label}
        {active && <Icon className="size-3" aria-hidden />}
      </button>
    </TH>
  );
}

function IssuePanel({
  projectId,
  issueId,
  canEdit,
  canDelete,
  canSeeRuns,
  onClose,
}: {
  projectId: string;
  issueId: string;
  canEdit: boolean;
  canDelete: boolean;
  canSeeRuns: boolean;
  onClose: () => void;
}) {
  const { data: issue, isPending, error } = useIssue(issueId);
  const { byId } = useStatusMap();
  const [tab, setTab] = useState<"details" | "comments" | "history">("details");
  const [dialog, setDialog] = useState<"edit" | "status" | "delete" | null>(
    null,
  );
  const queryClient = useQueryClient();
  const toast = useToast();
  const remove = useMutation({
    mutationFn: () => api(`/issues/${issueId}`, { method: "DELETE" }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: keys.issues(projectId) });
      toast(`${issue?.key} deleted`);
      onClose();
    },
  });
  const saved = (i: IssueDetail) => {
    queryClient.setQueryData(keys.issue(i.id), i);
    setDialog(null);
  };

  return (
    <Drawer
      open
      wide
      onOpenChange={(o) => !o && onClose()}
      title={issue ? `${issue.key} ${issue.title}` : "Issue"}
    >
      {isPending ? (
        <PageSpinner />
      ) : !issue ? (
        <p className="text-sm text-danger">
          {error ? errorText(error) : "Issue not found"}
        </p>
      ) : (
        <div className="space-y-5">
          <div className="flex flex-wrap items-center gap-2">
            <IssueStatusBadge status={issue.status} />
            <PriorityBadge priority={issue.priority} />
            <span className="flex-1" />
            {canEdit && (
              <>
                <Button size="sm" onClick={() => setDialog("status")}>
                  Change status
                </Button>
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={() => setDialog("edit")}
                >
                  <Pencil className="size-4" /> Edit
                </Button>
              </>
            )}
            {canDelete && (
              <MenuRoot>
                <MenuTrigger asChild>
                  <Button
                    size="sm"
                    variant="secondary"
                    aria-label="More actions"
                  >
                    <MoreHorizontal className="size-4" />
                  </Button>
                </MenuTrigger>
                <MenuContent>
                  <MenuItem danger onSelect={() => setDialog("delete")}>
                    <Trash2 className="size-4" /> Delete issue
                  </MenuItem>
                </MenuContent>
              </MenuRoot>
            )}
          </div>

          <div role="tablist" className="flex gap-4 border-b border-border">
            {(["details", "comments", "history"] as const).map((t) => (
              <button
                key={t}
                role="tab"
                aria-selected={tab === t}
                onClick={() => setTab(t)}
                className={clsx(
                  "-mb-px border-b-2 px-1 pb-2 text-sm font-medium",
                  tab === t
                    ? "border-brand text-fg"
                    : "border-transparent text-muted hover:text-fg",
                )}
              >
                {t === "details"
                  ? "Details"
                  : t === "comments"
                    ? "Comments"
                    : `History (${issue.events.length})`}
              </button>
            ))}
          </div>

          {tab === "details" ? (
            <div className="space-y-5">
              <dl className="grid grid-cols-[8rem_1fr] gap-x-4 gap-y-2 text-sm">
                <dt className="text-muted">Assignee</dt>
                <dd>{issue.assignee_name ?? "Nobody"}</dd>
                <dt className="text-muted">Reporter</dt>
                <dd>{issue.reporter_name ?? "A former member"}</dd>
                <dt className="text-muted">Due date</dt>
                <dd>
                  {issue.due_date ? formatDay(issue.due_date) : "Not set"}
                </dd>
                <dt className="text-muted">Estimate</dt>
                <dd>{formatMinutes(issue.estimate_minutes) || "Not set"}</dd>
                <dt className="text-muted">Time spent</dt>
                <dd>{formatMinutes(issue.time_spent_minutes) || "Not set"}</dd>
                <dt className="text-muted">Created</dt>
                <dd>{formatDateTime(issue.created_at)}</dd>
              </dl>
              <section>
                <h3 className="mb-1 text-sm font-semibold">Description</h3>
                {issue.description ? (
                  <RichTextView html={issue.description} />
                ) : (
                  <p className="text-sm text-muted">No description.</p>
                )}
              </section>
              <section>
                <h3 className="mb-2 text-sm font-semibold">Files</h3>
                <Files
                  ownerType="issue"
                  ownerId={issue.id}
                  limit={ISSUE_FILES}
                  canEdit={canEdit}
                  compact
                />
              </section>
              {canSeeRuns && (
                <section>
                  <h3 className="mb-2 text-sm font-semibold">
                    Linked results ({issue.results.length})
                  </h3>
                  {issue.results.length ? (
                    <ul className="divide-y divide-border rounded-md border border-border">
                      {issue.results.map((r) => (
                        <li
                          key={r.result_id}
                          className="flex items-center gap-3 px-3 py-2 text-sm"
                        >
                          <StatusPill status={byId.get(r.status_id)} />
                          <Link
                            to={`/projects/${projectId}/runs/${r.run_id}?case=${r.run_case_id}`}
                            className="min-w-0 flex-1 truncate hover:underline"
                          >
                            <span className="text-muted">{r.case_key}</span>{" "}
                            {r.case_title}
                          </Link>
                          <span className="text-xs whitespace-nowrap text-muted">
                            {r.run_key} · {r.created_by_name ?? "someone"} ·{" "}
                            {formatDateTime(r.created_at)}
                          </span>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="text-sm text-muted">
                      Not linked to any test result.
                    </p>
                  )}
                </section>
              )}
            </div>
          ) : tab === "comments" ? (
            <Comments
              projectId={projectId}
              ownerType="issue"
              ownerId={issue.id}
            />
          ) : (
            <ol className="space-y-3">
              {[...issue.events].reverse().map((e) => (
                <li
                  key={e.id}
                  className="border-l-2 border-border pl-3 text-sm"
                >
                  <p>
                    <span className="font-medium">
                      {e.actor_name ?? "Someone"}
                    </span>{" "}
                    {eventText(e)}
                  </p>
                  <p className="text-xs text-muted">
                    {formatDateTime(e.created_at)}
                  </p>
                  {e.kind === "status" && !!e.data.comment && (
                    <div className="mt-1 rounded-md bg-surface-2 px-3 py-2">
                      <RichTextView html={String(e.data.comment)} />
                    </div>
                  )}
                </li>
              ))}
            </ol>
          )}
        </div>
      )}
      {issue && dialog === "edit" && (
        <IssueFormModal
          projectId={projectId}
          issue={issue}
          onClose={() => setDialog(null)}
          onSaved={saved}
        />
      )}
      {issue && dialog === "status" && (
        <TransitionModal
          issue={issue}
          onClose={() => setDialog(null)}
          onSaved={saved}
        />
      )}
      <Modal
        open={dialog === "delete"}
        onOpenChange={(o) => !o && setDialog(null)}
        title={`Delete ${issue?.key}?`}
        description="The issue and its links to results are removed."
        footer={
          <>
            <Button variant="secondary" onClick={() => setDialog(null)}>
              Cancel
            </Button>
            <Button
              variant="danger"
              loading={remove.isPending}
              onClick={() => remove.mutate()}
            >
              Delete issue
            </Button>
          </>
        }
      >
        <p className="text-sm">“{issue?.title}”</p>
      </Modal>
    </Drawer>
  );
}

const FIELD_NAMES: Record<string, string> = {
  title: "title",
  description: "description",
  priority: "priority",
  assignee_id: "assignee",
  due_date: "due date",
  estimate_minutes: "estimate",
  time_spent_minutes: "time spent",
};

const MINUTE_FIELDS = ["estimate_minutes", "time_spent_minutes"];

function eventText(e: IssueEvent): string {
  const d = e.data;
  switch (e.kind) {
    case "created":
      return d.automatic
        ? "reported this issue (created automatically from a failed result)"
        : "reported this issue";
    case "status":
      return `changed the status from ${issueStatusLabel(d.from as IssueStatus)} to ${issueStatusLabel(d.to as IssueStatus)}`;
    case "linked":
      return "linked a test result";
    case "unlinked":
      return "unlinked a test result";
    default: {
      const parts: string[] = [];
      const fields = (d.fields as string[] | undefined) ?? [];
      if (fields.includes("assignee_id"))
        parts.push(
          d.assignee ? `assigned it to ${d.assignee}` : "unassigned it",
        );
      if (fields.includes("priority")) {
        const p = d.priority as { from: string; to: string };
        parts.push(`changed the priority from ${p.from} to ${p.to}`);
      }
      if (fields.includes("due_date"))
        parts.push(
          d.due_date
            ? `set the due date to ${formatDay(String(d.due_date))}`
            : "cleared the due date",
        );
      for (const f of MINUTE_FIELDS.filter((x) => fields.includes(x))) {
        const v = d[f] as number | null | undefined;
        parts.push(
          v === null || v === undefined
            ? `cleared the ${FIELD_NAMES[f]}`
            : `changed the ${FIELD_NAMES[f]} to ${formatMinutes(v) || "0m"}`,
        );
      }
      const rest = fields
        .filter(
          (f) =>
            !["assignee_id", "priority", "due_date", ...MINUTE_FIELDS].includes(
              f,
            ),
        )
        .map((f) => FIELD_NAMES[f] ?? f);
      if (rest.length) parts.push(`edited the ${rest.join(" and ")}`);
      return parts.join(", ") || "edited the issue";
    }
  }
}

/** "N selected · Delete · Clear" over the issues list, for people with Issues › Delete. */
function IssueBulkBar({
  projectId,
  ids,
  onDone,
}: {
  projectId: string;
  ids: string[];
  onDone: () => void;
}) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [confirm, setConfirm] = useState(false);
  const n = ids.length;
  const noun = `issue${n === 1 ? "" : "s"}`;
  const remove = useMutation({
    mutationFn: () =>
      api<{ count: number }>(`/projects/${projectId}/issues/bulk`, {
        method: "POST",
        body: { ids, action: "delete" },
      }),
    onSuccess: (r) => {
      toast(`Deleted ${r.count} issue${r.count === 1 ? "" : "s"}`);
      queryClient.invalidateQueries({ queryKey: keys.issues(projectId) });
      setConfirm(false);
      onDone();
    },
    onError: (e) => toast(errorText(e), "error"),
  });
  return (
    <div className="mb-3 flex items-center gap-3 rounded-md border border-border bg-surface-2 px-3 py-2 text-sm">
      <span className="font-medium">{n} selected</span>
      <Button size="sm" variant="danger" onClick={() => setConfirm(true)}>
        <Trash2 className="size-4" /> Delete
      </Button>
      <Button size="sm" variant="secondary" onClick={onDone}>
        Clear
      </Button>
      <Modal
        open={confirm}
        onOpenChange={(o) => !o && setConfirm(false)}
        title={`Delete ${n} ${noun}?`}
        description="They move to the recycle bin, where an admin can restore them."
        footer={
          <>
            <Button variant="secondary" onClick={() => setConfirm(false)}>
              Cancel
            </Button>
            <Button
              variant="danger"
              loading={remove.isPending}
              onClick={() => remove.mutate()}
            >
              Delete {n} {noun}
            </Button>
          </>
        }
      >
        <p className="text-sm">
          Their comments, files and links to results stay with them.
        </p>
      </Modal>
    </div>
  );
}
