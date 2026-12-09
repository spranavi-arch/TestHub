import { ArrowLeft, ChevronDown, ChevronRight } from "lucide-react";
import { useState, type FormEvent } from "react";

import type { Session } from "../App";
import { api, apiAll } from "../lib/api";
import type { CaseSummary, Project, Run, Suite } from "../lib/types";
import { Button, ErrorBox, inputClass, Spinner, useLoad } from "../ui";

/** Name a run and choose whole suites or sections, or single cases, from the project. */
export function NewRun({
  session,
  project,
  onCancel,
  onCreated,
}: {
  session: Session;
  project: Project;
  onCancel: () => void;
  onCreated: (runId: string) => void;
}) {
  const suites = useLoad(() => api<Suite[]>(`/projects/${project.id}/suites`), [project.id]);
  const [name, setName] = useState(`Run ${new Date().toLocaleDateString()}`);
  const [suiteIds, setSuiteIds] = useState<Set<string>>(new Set());
  const [sectionIds, setSectionIds] = useState<Set<string>>(new Set());
  const [caseIds, setCaseIds] = useState<Set<string>>(new Set());
  const [openSections, setOpenSections] = useState<Record<string, CaseSummary[] | "loading">>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const flip = (set: Set<string>, id: string, on: boolean) => {
    const next = new Set(set);
    if (on) next.add(id);
    else next.delete(id);
    return next;
  };

  async function expand(sectionId: string) {
    if (openSections[sectionId]) {
      setOpenSections(({ [sectionId]: _, ...rest }) => rest);
      return;
    }
    setOpenSections((cur) => ({ ...cur, [sectionId]: "loading" }));
    try {
      const cases = await apiAll<CaseSummary>(`/projects/${project.id}/cases`, { section_id: sectionId }, 500);
      setOpenSections((cur) => ({ ...cur, [sectionId]: cases }));
    } catch (e) {
      setError(session.handle(e));
      setOpenSections(({ [sectionId]: _, ...rest }) => rest);
    }
  }

  const nothing = suiteIds.size + sectionIds.size + caseIds.size === 0;

  async function create(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      let selection;
      if (caseIds.size === 0) {
        selection = { mode: "filter", filter: { suite_ids: [...suiteIds], section_ids: [...sectionIds] } };
      } else {
        // Single cases picked: list every chosen case (whole suites and sections included).
        const ids = new Set(caseIds);
        for (const suite_id of suiteIds) {
          for (const c of await apiAll<CaseSummary>(`/projects/${project.id}/cases`, { suite_id }, 500)) ids.add(c.id);
        }
        for (const section_id of sectionIds) {
          for (const c of await apiAll<CaseSummary>(`/projects/${project.id}/cases`, { section_id }, 500)) ids.add(c.id);
        }
        selection = { mode: "manual", case_ids: [...ids] };
      }
      const run = await api<Run>(`/projects/${project.id}/runs`, { method: "POST", body: { name: name.trim(), selection } });
      onCreated(run.id);
    } catch (err) {
      setError(session.handle(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={create} className="flex h-full flex-col">
      <div className="flex items-center gap-1 border-b border-border bg-surface px-3 py-2">
        <Button variant="ghost" size="sm" onClick={onCancel} aria-label="Back to runs">
          <ArrowLeft className="size-4" />
        </Button>
        <h2 className="font-semibold">New run in {project.key}</h2>
      </div>
      <div className="min-h-0 flex-1 space-y-3 overflow-y-auto p-3">
        <div>
          <label htmlFor="run-name" className="mb-1 block text-sm font-medium">
            Name
          </label>
          <input id="run-name" className={inputClass} value={name} maxLength={200} onChange={(e) => setName(e.target.value)} required />
        </div>
        <div>
          <p className="mb-1 text-sm font-medium">Test cases</p>
          <p className="mb-2 text-xs text-muted">Tick whole suites or sections, or open a section to pick single cases.</p>
          {suites.loading && !suites.data ? (
            <Spinner />
          ) : suites.error ? (
            <ErrorBox message={session.handle(suites.error)} />
          ) : (
            <ul className="space-y-1">
              {suites.data!.map((suite) => (
                <li key={suite.id}>
                  <label className="flex items-center gap-1.5 font-semibold">
                    <input
                      type="checkbox"
                      checked={suiteIds.has(suite.id)}
                      onChange={(e) => setSuiteIds(flip(suiteIds, suite.id, e.target.checked))}
                    />
                    {suite.name} <span className="text-xs font-normal text-muted">({suite.case_count})</span>
                  </label>
                  <ul className="ml-5">
                    {suite.sections.map((section) => {
                      const cases = openSections[section.id];
                      const covered = suiteIds.has(suite.id);
                      return (
                        <li key={section.id}>
                          <div className="flex items-center gap-1.5 py-0.5">
                            <input
                              type="checkbox"
                              aria-label={`Include ${section.name}`}
                              disabled={covered}
                              checked={covered || sectionIds.has(section.id)}
                              onChange={(e) => setSectionIds(flip(sectionIds, section.id, e.target.checked))}
                            />
                            <button type="button" className="flex items-center gap-1 text-left" onClick={() => void expand(section.id)}>
                              {cases ? <ChevronDown className="size-3" /> : <ChevronRight className="size-3" />}
                              {section.name} <span className="text-xs text-muted">({section.case_count})</span>
                            </button>
                          </div>
                          {cases === "loading" && <p className="ml-6 text-xs text-muted">Loading…</p>}
                          {Array.isArray(cases) && (
                            <ul className="ml-6">
                              {cases.map((c) => (
                                <li key={c.id}>
                                  <label className="flex items-center gap-1.5 py-0.5">
                                    <input
                                      type="checkbox"
                                      disabled={covered || sectionIds.has(section.id)}
                                      checked={covered || sectionIds.has(section.id) || caseIds.has(c.id)}
                                      onChange={(e) => setCaseIds(flip(caseIds, c.id, e.target.checked))}
                                    />
                                    <span className="truncate">
                                      <span className="font-mono text-xs text-muted">{c.key}</span> {c.title}
                                    </span>
                                  </label>
                                </li>
                              ))}
                            </ul>
                          )}
                        </li>
                      );
                    })}
                  </ul>
                </li>
              ))}
            </ul>
          )}
        </div>
        {error && <ErrorBox message={error} />}
      </div>
      <div className="border-t border-border bg-surface px-3 py-2">
        <Button type="submit" className="w-full" loading={busy} disabled={nothing || !name.trim()}>
          Create run
        </Button>
      </div>
    </form>
  );
}
