import { useInfiniteQuery } from "@tanstack/react-query";
import { Download, ScrollText } from "lucide-react";
import { useState } from "react";

import { api } from "../../api/client";
import { useAdminUsers, useProjects } from "../../api/hooks";
import type { AuditPage } from "../../api/types";
import { Button } from "../../components/ui/Button";
import { EmptyState } from "../../components/ui/EmptyState";
import { Input, Select } from "../../components/ui/Input";
import { PageSpinner } from "../../components/ui/Spinner";
import { Table, TD, TH, THead, TR } from "../../components/ui/Table";
import { formatDateTime } from "../../lib/format";
import { PageHeader } from "../PageHeader";
import { describeActivity } from "../project/activityText";

const AREAS = [
  { value: "", label: "All actions" },
  { value: "case", label: "Test cases" },
  { value: "suite", label: "Suites" },
  { value: "section", label: "Sections" },
  { value: "run", label: "Test runs" },
  { value: "plan", label: "Test plans" },
  { value: "issue", label: "Issues" },
  { value: "requirement", label: "Requirements" },
  { value: "comment", label: "Comments" },
  { value: "member", label: "Project members" },
  { value: "project", label: "Projects" },
  { value: "invite", label: "Invitations" },
  { value: "user", label: "Users" },
  { value: "role", label: "Roles" },
  { value: "statuses", label: "Result statuses" },
  { value: "settings", label: "Settings" },
];

/** A local calendar day to the start of that day (or the next day) in UTC. */
function dayStart(day: string, next = false) {
  if (!day) return "";
  const [y, m, d] = day.split("-").map(Number);
  return new Date(y, m - 1, d + (next ? 1 : 0)).toISOString();
}

export function AdminAuditLog() {
  const { data: users = [] } = useAdminUsers();
  const { data: projects = [] } = useProjects();
  const [actor, setActor] = useState("");
  const [area, setArea] = useState("");
  const [projectId, setProjectId] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");

  const filter = new URLSearchParams();
  if (actor) filter.set("actor_id", actor);
  // Bulk actions are logged in the plural ("cases.deleted"), single ones in the singular ("case.deleted").
  if (area) filter.set("action", `${area}.,${area}s.`);
  if (projectId) filter.set("project_id", projectId);
  if (from) filter.set("since", dayStart(from));
  if (to) filter.set("until", dayStart(to, true));

  const log = useInfiniteQuery({
    queryKey: ["admin", "audit-log", filter.toString()],
    initialPageParam: "",
    queryFn: ({ pageParam }) => {
      const s = new URLSearchParams(filter);
      s.set("limit", "50");
      if (pageParam) s.set("before", pageParam);
      return api<AuditPage>(`/admin/audit-log?${s}`);
    },
    getNextPageParam: (last) => last.next_before ?? undefined,
  });
  const rows = log.data?.pages.flatMap((p) => p.items) ?? [];

  return (
    <div className="max-w-6xl">
      <PageHeader
        title="Audit log"
        subtitle="Everything that changed in your organization, who changed it, and when."
        actions={
          <a href={`/api/v1/admin/audit-log.csv?${filter}`} download>
            <Button variant="secondary" tabIndex={-1}>
              <Download className="size-4" /> Export CSV
            </Button>
          </a>
        }
      />
      <div className="mb-4 flex flex-wrap items-end gap-2">
        <Select
          aria-label="Person"
          value={actor}
          onChange={(e) => setActor(e.target.value)}
          className="w-48"
        >
          <option value="">Everyone</option>
          {users.map((u) => (
            <option key={u.id} value={u.id}>
              {u.name}
            </option>
          ))}
        </Select>
        <Select
          aria-label="Action"
          value={area}
          onChange={(e) => setArea(e.target.value)}
          className="w-44"
        >
          {AREAS.map((a) => (
            <option key={a.value} value={a.value}>
              {a.label}
            </option>
          ))}
        </Select>
        <Select
          aria-label="Project"
          value={projectId}
          onChange={(e) => setProjectId(e.target.value)}
          className="w-48"
        >
          <option value="">All projects</option>
          {projects.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </Select>
        <label className="flex items-center gap-1.5 text-sm text-muted">
          From
          <Input
            type="date"
            value={from}
            onChange={(e) => setFrom(e.target.value)}
            className="w-40"
          />
        </label>
        <label className="flex items-center gap-1.5 text-sm text-muted">
          To
          <Input
            type="date"
            value={to}
            onChange={(e) => setTo(e.target.value)}
            className="w-40"
          />
        </label>
      </div>
      {log.isPending ? (
        <PageSpinner />
      ) : !rows.length ? (
        <EmptyState
          icon={ScrollText}
          title="Nothing found"
          text="Try fewer filters or a wider date range."
        />
      ) : (
        <>
          <Table>
            <THead>
              <tr>
                <TH className="w-44">When</TH>
                <TH className="w-44">Person</TH>
                <TH>What happened</TH>
                <TH className="w-44">Project</TH>
              </tr>
            </THead>
            <tbody>
              {rows.map((a) => (
                <TR key={a.id}>
                  <TD className="whitespace-nowrap text-muted">
                    {formatDateTime(a.at)}
                  </TD>
                  <TD>{a.actor_name ?? "System"}</TD>
                  <TD>
                    {describeActivity(a)}
                    <span className="block font-mono text-xs text-muted">
                      {a.action}
                    </span>
                  </TD>
                  <TD className="text-muted">{a.project_name ?? "—"}</TD>
                </TR>
              ))}
            </tbody>
          </Table>
          {log.hasNextPage && (
            <div className="mt-4 flex justify-center">
              <Button
                variant="secondary"
                loading={log.isFetchingNextPage}
                onClick={() => log.fetchNextPage()}
              >
                Load more
              </Button>
            </div>
          )}
        </>
      )}
    </div>
  );
}
