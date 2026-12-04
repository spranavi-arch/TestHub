import { useState } from "react";

import { useActivityFeed, useProjectPeople } from "../../api/hooks";
import { Button } from "../../components/ui/Button";
import { Input, Select } from "../../components/ui/Input";
import { Spinner } from "../../components/ui/Spinner";
import { formatDateTime, timeAgo } from "../../lib/format";
import { describeActivity } from "./activityText";

const KINDS = [
  { value: "", label: "Everything" },
  { value: "test_case,suite,section", label: "Test cases" },
  { value: "test_run", label: "Test runs" },
  { value: "test_plan", label: "Test plans" },
  { value: "issue", label: "Issues" },
  { value: "requirement", label: "Requirements" },
  { value: "project,invitation,user", label: "Project and members" },
];

function dayStart(day: string, next = false) {
  if (!day) return undefined;
  const [y, m, d] = day.split("-").map(Number);
  return new Date(y, m - 1, d + (next ? 1 : 0)).toISOString();
}

/** The project's activity stream, with filters and "Load more". */
export function ActivityFeed({
  projectId,
  timeZone,
}: {
  projectId: string;
  timeZone?: string;
}) {
  const { data: members = [] } = useProjectPeople(projectId);
  const [actor, setActor] = useState("");
  const [kind, setKind] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const feed = useActivityFeed(projectId, {
    actor_id: actor || undefined,
    entity_type: kind ? kind.split(",") : undefined,
    since: dayStart(from),
    until: dayStart(to, true),
  });
  const rows = feed.data?.pages.flat() ?? [];
  const filtered = !!(actor || kind || from || to);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-2">
        <Select
          aria-label="Person"
          value={actor}
          onChange={(e) => setActor(e.target.value)}
          className="w-40"
        >
          <option value="">Everyone</option>
          {members.map((m) => (
            <option key={m.user_id} value={m.user_id}>
              {m.name}
            </option>
          ))}
        </Select>
        <Select
          aria-label="Kind of item"
          value={kind}
          onChange={(e) => setKind(e.target.value)}
          className="w-44"
        >
          {KINDS.map((k) => (
            <option key={k.value} value={k.value}>
              {k.label}
            </option>
          ))}
        </Select>
        <Input
          type="date"
          aria-label="From"
          title="From"
          value={from}
          onChange={(e) => setFrom(e.target.value)}
          className="w-36"
        />
        <Input
          type="date"
          aria-label="To"
          title="To"
          value={to}
          onChange={(e) => setTo(e.target.value)}
          className="w-36"
        />
        {filtered && (
          <Button
            variant="secondary"
            onClick={() => {
              setActor("");
              setKind("");
              setFrom("");
              setTo("");
            }}
          >
            Clear
          </Button>
        )}
      </div>
      {feed.isPending ? (
        <Spinner />
      ) : rows.length ? (
        <>
          <ol className="space-y-4">
            {rows.map((a) => (
              <li key={a.id} className="flex gap-3 text-sm">
                <span
                  className="mt-1.5 size-2 shrink-0 rounded-full bg-brand"
                  aria-hidden
                />
                <div>
                  <p>
                    <span className="font-medium">
                      {a.actor_name ?? "Someone"}
                    </span>{" "}
                    {describeActivity(a)}
                  </p>
                  <p
                    className="text-xs text-muted"
                    title={formatDateTime(a.at, timeZone)}
                  >
                    {timeAgo(a.at)}
                  </p>
                </div>
              </li>
            ))}
          </ol>
          {feed.hasNextPage && (
            <Button
              variant="secondary"
              size="sm"
              loading={feed.isFetchingNextPage}
              onClick={() => feed.fetchNextPage()}
            >
              Load more
            </Button>
          )}
        </>
      ) : (
        <p className="text-sm text-muted">
          {filtered ? "Nothing matches these filters." : "No activity yet."}
        </p>
      )}
    </div>
  );
}
