import clsx from "clsx";
import { ArrowLeft, ChevronDown, ChevronRight, ExternalLink, Lock, Search } from "lucide-react";
import { useMemo, useState } from "react";

import type { Session } from "../App";
import { api, apiAll } from "../lib/api";
import type { Project, Run, RunCase } from "../lib/types";
import { Button, ErrorBox, inputClass, Note, Spinner, useLoad } from "../ui";
import { BulkBar } from "./BulkBar";
import { CaseDetail } from "./CaseDetail";

interface SectionGroup {
  id: string;
  name: string;
  cases: RunCase[];
}
interface SuiteGroup {
  id: string;
  name: string;
  sections: SectionGroup[];
}

/** Suites → sections → cases, in the run's order. */
function group(cases: RunCase[]): SuiteGroup[] {
  const suites = new Map<string, SuiteGroup>();
  for (const c of cases) {
    let suite = suites.get(c.suite_id);
    if (!suite) suites.set(c.suite_id, (suite = { id: c.suite_id, name: c.suite_name, sections: [] }));
    let section = suite.sections.find((s) => s.id === c.section_id);
    if (!section) suite.sections.push((section = { id: c.section_id, name: c.section_name, cases: [] }));
    section.cases.push(c);
  }
  return [...suites.values()];
}

export function RunView({
  session,
  project,
  runId,
  onBack,
}: {
  session: Session;
  project: Project;
  runId: string;
  onBack: () => void;
}) {
  const run = useLoad(() => api<Run>(`/runs/${runId}`), [runId]);
  const cases = useLoad(() => apiAll<RunCase>(`/runs/${runId}/cases`), [runId]);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [closed, setClosed] = useState<Set<string>>(new Set());
  const [q, setQ] = useState("");
  const [mine, setMine] = useState(false);
  const [statusFilter, setStatusFilter] = useState("");
  const [open, setOpen] = useState<RunCase | null>(null);

  const status = useMemo(() => new Map(session.statuses.map((s) => [s.id, s])), [session.statuses]);
  const visible = useMemo(() => {
    const words = q.trim().toLowerCase();
    return (cases.data ?? []).filter(
      (c) =>
        (!words || c.title.toLowerCase().includes(words) || c.key.toLowerCase().includes(words)) &&
        (!mine || c.assignee_id === session.me.user.id) &&
        (!statusFilter || c.status_id === statusFilter),
    );
  }, [cases.data, q, mine, statusFilter, session.me.user.id]);
  const tree = useMemo(() => group(visible), [visible]);

  const locked = !!run.data?.is_locked;
  // Rule 4: testers record results only on their own cases; Test Run › Edit (Leads, admins) on any.
  const canEditRun = project.my_permissions.includes("test_run.edit");
  const mayPick = (c: RunCase) => canEditRun || c.assignee_id === session.me.user.id;
  const toggle = (ids: string[], on: boolean) =>
    setSelected((current) => {
      const next = new Set(current);
      for (const id of ids) {
        if (on) next.add(id);
        else next.delete(id);
      }
      return next;
    });
  const fold = (id: string) =>
    setClosed((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  if ((run.loading && !run.data) || (cases.loading && !cases.data)) return <Spinner />;
  const error = run.error ?? cases.error;
  if (error) return <div className="p-3"><ErrorBox message={session.handle(error)} /></div>;

  const chosen = (cases.data ?? []).filter((c) => selected.has(c.id));
  const webLink = `${session.server}/projects/${project.id}/runs/${runId}`;

  return (
    <div className="flex h-full flex-col">
      <div className="space-y-2 border-b border-border bg-surface px-3 py-2">
        <div className="flex items-center gap-1">
          <Button variant="ghost" size="sm" onClick={onBack} aria-label="Back to runs">
            <ArrowLeft className="size-4" />
          </Button>
          <span className="font-mono text-xs text-muted">{run.data!.key}</span>
          <span className="truncate font-medium">{run.data!.name}</span>
          <a href={webLink} target="_blank" rel="noreferrer" className="ml-auto text-muted hover:text-brand" title="Open in TestHub">
            <ExternalLink className="size-4" />
          </a>
        </div>
        {locked && (
          <Note>
            <Lock className="mr-1 inline size-3.5" />
            This run is locked, so results can't be added.
          </Note>
        )}
        <div className="flex gap-1.5">
          <div className="relative flex-1">
            <Search className="absolute top-2 left-2 size-3.5 text-muted" />
            <input
              className={inputClass + " pl-7"}
              placeholder="Search cases"
              aria-label="Search cases"
              value={q}
              onChange={(e) => setQ(e.target.value)}
            />
          </div>
          <select
            aria-label="Status"
            className={inputClass + " w-28"}
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
          >
            <option value="">All statuses</option>
            {session.statuses.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </select>
        </div>
        <label className="flex items-center gap-1.5 text-xs text-muted">
          <input type="checkbox" checked={mine} onChange={(e) => setMine(e.target.checked)} /> Assigned to me
        </label>
        {!canEditRun && !locked && (
          <p className="text-xs text-muted">You can record results on cases assigned to you. Others&apos; cases are shown for reference.</p>
        )}
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-2 py-2">
        {tree.length === 0 && <p className="py-6 text-center text-sm text-muted">No cases match.</p>}
        {tree.map((suite) => (
          <div key={suite.id} className="mb-2">
            <button type="button" className="flex w-full items-center gap-1 py-1 text-left font-semibold" onClick={() => fold(suite.id)}>
              {closed.has(suite.id) ? <ChevronRight className="size-3.5" /> : <ChevronDown className="size-3.5" />}
              {suite.name}
            </button>
            {!closed.has(suite.id) &&
              suite.sections.map((section) => {
                const ids = section.cases.filter(mayPick).map((c) => c.id);
                const all = ids.length > 0 && ids.every((id) => selected.has(id));
                return (
                  <div key={section.id} className="ml-3">
                    <div className="flex items-center gap-1.5 py-1">
                      {!locked && ids.length > 0 && (
                        <input
                          type="checkbox"
                          aria-label={`Select all in ${section.name}`}
                          checked={all}
                          ref={(el) => {
                            if (el) el.indeterminate = !all && ids.some((id) => selected.has(id));
                          }}
                          onChange={(e) => toggle(ids, e.target.checked)}
                        />
                      )}
                      <button type="button" className="flex items-center gap-1 text-left text-muted" onClick={() => fold(section.id)}>
                        {closed.has(section.id) ? <ChevronRight className="size-3" /> : <ChevronDown className="size-3" />}
                        {section.name} <span className="text-xs">({section.cases.length})</span>
                      </button>
                    </div>
                    {!closed.has(section.id) && (
                      <ul className="ml-2 border-l border-border">
                        {section.cases.map((c) => {
                          const s = status.get(c.status_id);
                          return (
                            <li
                              key={c.id}
                              className={clsx("flex items-center gap-1.5 rounded py-1 pr-1 pl-2", selected.has(c.id) && "bg-brand-soft")}
                            >
                              {!locked && !mayPick(c) && <span className="w-[13px] shrink-0" aria-hidden />}
                              {!locked && mayPick(c) && (
                                <input
                                  type="checkbox"
                                  aria-label={`Select ${c.key}`}
                                  checked={selected.has(c.id)}
                                  onChange={(e) => toggle([c.id], e.target.checked)}
                                />
                              )}
                              <span className="size-2 shrink-0 rounded-full" style={{ background: s?.color }} title={s?.name} />
                              <button type="button" className="min-w-0 flex-1 truncate text-left hover:underline" onClick={() => setOpen(c)}>
                                <span className="font-mono text-xs text-muted">{c.key}</span> {c.title}
                              </button>
                              {c.assignee_name && (
                                <span className="max-w-20 shrink-0 truncate text-[11px] text-muted" title={`Assigned to ${c.assignee_name}`}>
                                  {c.assignee_id === session.me.user.id ? "Me" : c.assignee_name.split(" ")[0]}
                                </span>
                              )}
                            </li>
                          );
                        })}
                      </ul>
                    )}
                  </div>
                );
              })}
          </div>
        ))}
      </div>

      {!locked && chosen.length > 0 && (
        <BulkBar
          session={session}
          project={project}
          runId={runId}
          cases={chosen}
          canAssign={canEditRun}
          onClear={() => setSelected(new Set())}
          onChanged={(clear) => {
            if (clear) setSelected(new Set());
            cases.reload();
            run.reload();
          }}
        />
      )}
      {open && (
        <CaseDetail
          session={session}
          project={project}
          runCase={open}
          locked={locked}
          mayRecord={mayPick(open)}
          webLink={`${webLink}?case=${open.id}`}
          onChanged={() => {
            cases.reload();
            run.reload();
          }}
          onClose={() => setOpen(null)}
        />
      )}
    </div>
  );
}
