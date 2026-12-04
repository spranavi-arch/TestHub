import { useMutation, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { CalendarClock, ClipboardList, PlayCircle } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router";

import { api, errorText } from "../api/client";
import { keys, useMyWork, useNotifications, useStatusMap } from "../api/hooks";
import type { MyQueueItem, MyRun } from "../api/types";
import { Button } from "../components/ui/Button";
import { EmptyState } from "../components/ui/EmptyState";
import { Checkbox, Select } from "../components/ui/Input";
import { PageSpinner } from "../components/ui/Spinner";
import { Table, TD, TH, THead, TR } from "../components/ui/Table";
import { useToast } from "../components/ui/Toast";
import { formatDay } from "../lib/format";
import { PriorityBadge } from "./cases/Priority";
import { NotificationRow, useMarkRead } from "../layout/NotificationBell";
import { PageHeader } from "./PageHeader";
import { StatusPill } from "./runs/Status";

function today() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function Deadline({ day }: { day: string | null }) {
  if (!day) return <span className="text-muted">—</span>;
  const overdue = day < today();
  return (
    <span
      className={clsx(
        "inline-flex items-center gap-1 whitespace-nowrap",
        overdue ? "font-medium text-danger" : "text-muted",
      )}
    >
      <CalendarClock className="size-3.5" aria-hidden />
      {formatDay(day)}
      {overdue && <span className="sr-only">(overdue)</span>}
    </span>
  );
}

export function MyWork() {
  const { data, isPending } = useMyWork();
  if (isPending) return <PageSpinner />;
  const runs = data?.runs ?? [];
  const queue = data?.queue ?? [];
  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <PageHeader
        title="My Work"
        subtitle="Your active test runs and the test cases waiting for you, across all projects."
      />
      <UnreadMessages />
      {runs.length === 0 ? (
        <EmptyState
          icon={ClipboardList}
          title="Nothing assigned to you"
          text="When a lead assigns you test cases in a run, the run and its cases appear here."
          action={
            <Link
              to="/projects"
              className="text-sm font-medium text-brand hover:underline"
            >
              Go to projects
            </Link>
          }
        />
      ) : (
        <>
          <ActiveRuns runs={runs} />
          <Queue queue={queue} />
        </>
      )}
    </div>
  );
}

function ActiveRuns({ runs }: { runs: MyRun[] }) {
  return (
    <section>
      <h2 className="mb-2 text-sm font-semibold">Active test runs</h2>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {runs.map((r) => {
          const pct = r.my_total
            ? Math.round((100 * r.my_completed) / r.my_total)
            : 0;
          return (
            <Link
              key={r.id}
              to={`/projects/${r.project_id}/runs/${r.id}?mine=1`}
              className="group rounded-lg border border-border bg-surface p-4 hover:border-brand"
            >
              <p className="text-xs text-muted">{r.project_name}</p>
              <p className="mt-0.5 flex items-center gap-1.5 font-medium group-hover:text-brand">
                <PlayCircle className="size-4 shrink-0 text-muted" />
                <span className="text-muted">{r.key}</span>
                <span className="truncate">{r.name}</span>
              </p>
              <div className="mt-3 flex items-center gap-2">
                <div
                  className="h-2 flex-1 overflow-hidden rounded-full bg-surface-2"
                  role="img"
                  aria-label={`${r.my_completed} of ${r.my_total} of your cases done`}
                >
                  <div
                    className="h-full rounded-full bg-brand"
                    style={{ width: `${pct}%` }}
                  />
                </div>
                <span className="text-xs whitespace-nowrap tabular-nums">
                  {r.my_completed} / {r.my_total}
                </span>
              </div>
              <div className="mt-2 text-xs">
                <Deadline day={r.deadline} />
              </div>
            </Link>
          );
        })}
      </div>
    </section>
  );
}

function Queue({ queue }: { queue: MyQueueItem[] }) {
  const { list: statuses, byId } = useStatusMap();
  const [checked, setChecked] = useState<Set<string>>(new Set());
  const [statusId, setStatusId] = useState("");
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const toast = useToast();
  const allChecked =
    queue.length > 0 && queue.every((q) => checked.has(q.run_case_id));

  // Bulk results are recorded per run, so the selection is split by run.
  const record = useMutation({
    mutationFn: async () => {
      const byRun = new Map<string, string[]>();
      for (const q of queue) {
        if (!checked.has(q.run_case_id)) continue;
        byRun.set(q.run_id, [...(byRun.get(q.run_id) ?? []), q.run_case_id]);
      }
      let count = 0;
      for (const [runId, ids] of byRun) {
        const r = await api<{ count: number }>(`/runs/${runId}/results/bulk`, {
          method: "POST",
          body: { run_case_ids: ids, status_id: statusId },
        });
        count += r.count;
      }
      return count;
    },
    onSuccess: (count) => {
      toast(
        `${byId.get(statusId)?.name} recorded for ${count} case${count === 1 ? "" : "s"}`,
      );
      setChecked(new Set());
      setStatusId("");
    },
    onError: (e) => toast(errorText(e), "error"),
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: keys.myWork });
      queryClient.invalidateQueries({ queryKey: ["runs"] });
      queryClient.invalidateQueries({ queryKey: ["run-cases"] });
    },
  });

  return (
    <section>
      <div className="mb-2 flex items-center gap-3">
        <h2 className="text-sm font-semibold">Testing queue</h2>
        <span className="text-xs text-muted">
          {queue.length} case{queue.length === 1 ? "" : "s"} without a final
          result
        </span>
      </div>
      {checked.size > 0 && (
        <div className="mb-2 flex flex-wrap items-center gap-2 rounded-lg border border-border bg-brand-soft/50 px-3 py-2 text-sm">
          <span className="font-medium">{checked.size} selected</span>
          <div className="w-40">
            <Select
              aria-label="Result for selected cases"
              className="h-8"
              value={statusId}
              onChange={(e) => setStatusId(e.target.value)}
            >
              <option value="">Choose a result…</option>
              {statuses
                .filter((s) => s.system_key !== "untested")
                .map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name}
                  </option>
                ))}
            </Select>
          </div>
          <Button
            size="sm"
            disabled={!statusId}
            loading={record.isPending}
            onClick={() => record.mutate()}
          >
            Record result
          </Button>
          <Button
            size="sm"
            variant="ghost"
            onClick={() => setChecked(new Set())}
          >
            Clear
          </Button>
        </div>
      )}
      {queue.length === 0 ? (
        <p className="rounded-lg border border-border bg-surface p-6 text-center text-sm text-muted">
          All caught up: every case assigned to you has a final result.
        </p>
      ) : (
        <Table>
          <THead>
            <tr>
              <TH className="w-10">
                <Checkbox
                  aria-label="Select all in queue"
                  checked={allChecked}
                  onChange={() =>
                    setChecked(
                      allChecked
                        ? new Set()
                        : new Set(queue.map((q) => q.run_case_id)),
                    )
                  }
                />
              </TH>
              <TH className="w-24">Key</TH>
              <TH>Title</TH>
              <TH className="w-28">Priority</TH>
              <TH className="w-32">Status</TH>
              <TH className="w-36">Due</TH>
            </tr>
          </THead>
          <tbody>
            {queue.map((q) => (
              <TR
                key={q.run_case_id}
                className="cursor-pointer hover:bg-surface-2"
                onClick={() =>
                  navigate(
                    `/projects/${q.project_id}/runs/${q.run_id}?case=${q.run_case_id}&mine=1`,
                  )
                }
              >
                <TD className="py-2" onClick={(e) => e.stopPropagation()}>
                  <Checkbox
                    aria-label={`Select ${q.key}`}
                    checked={checked.has(q.run_case_id)}
                    onChange={() =>
                      setChecked((s) => {
                        const n = new Set(s);
                        if (n.has(q.run_case_id)) n.delete(q.run_case_id);
                        else n.add(q.run_case_id);
                        return n;
                      })
                    }
                  />
                </TD>
                <TD className="py-2 font-medium whitespace-nowrap text-muted">
                  {q.key}
                </TD>
                <TD className="py-2">
                  <span className="line-clamp-1">{q.title}</span>
                  <span className="text-xs text-muted">
                    {q.run_key} · {q.run_name}
                  </span>
                </TD>
                <TD className="py-2">
                  <PriorityBadge priority={q.priority} />
                </TD>
                <TD className="py-2">
                  <StatusPill status={byId.get(q.status_id)} />
                </TD>
                <TD className="py-2 text-xs">
                  <Deadline day={q.deadline} />
                </TD>
              </TR>
            ))}
          </tbody>
        </Table>
      )}
    </section>
  );
}

/** Mentions and assignments not read yet (the same list as the bell). */
function UnreadMessages() {
  const { data } = useNotifications();
  const markRead = useMarkRead();
  const navigate = useNavigate();
  const unread = (data?.items ?? []).filter((n) => !n.read);
  if (!unread.length) return null;
  return (
    <section>
      <div className="mb-2 flex items-center">
        <h2 className="text-sm font-semibold">
          Unread messages ({data?.unread ?? unread.length})
        </h2>
        <button
          type="button"
          className="ml-auto text-xs text-brand hover:underline"
          onClick={() => markRead.mutate({ all: true })}
        >
          Mark all read
        </button>
      </div>
      <div className="divide-y divide-border overflow-hidden rounded-lg border border-border bg-surface">
        {unread.slice(0, 10).map((n) => (
          <NotificationRow
            key={n.id}
            n={n}
            onOpen={(x) => {
              markRead.mutate({ ids: [x.id] });
              navigate(x.path);
            }}
          />
        ))}
      </div>
    </section>
  );
}
