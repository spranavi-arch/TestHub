import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import {
  ChevronDown,
  Filter,
  ListChecks,
  MousePointerClick,
} from "lucide-react";
import {
  useEffect,
  useMemo,
  useState,
  type FormEvent,
  type ReactNode,
} from "react";

import { api, errorText } from "../../api/client";
import {
  keys,
  useAllCases,
  useCaseTypes,
  usePlans,
  useSuites,
} from "../../api/hooks";
import type {
  Priority,
  Run,
  Selection,
  SelectionFilter,
  Suite,
} from "../../api/types";
import { Button } from "../../components/ui/Button";
import { Drawer } from "../../components/ui/Drawer";
import { Field, FormError } from "../../components/ui/Field";
import { Checkbox, Input, Select, Textarea } from "../../components/ui/Input";
import { Spinner } from "../../components/ui/Spinner";
import { useToast } from "../../components/ui/Toast";
import { PRIORITIES } from "../cases/Priority";
import { AssignTable, CasePickTable } from "./RunCaseTables";

/** Today as YYYY-MM-DD in the browser's time zone. */
function todayLocal() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

/** create: a new run. details: name, description, deadline. selection: which cases are in the run. */
export type WizardMode =
  | { kind: "create"; planId?: string }
  | { kind: "details"; run: Run }
  | { kind: "selection"; run: Run; caseIds: string[] };

const emptyFilter = (): SelectionFilter => ({
  suite_ids: [],
  section_ids: [],
  type_ids: [],
  priorities: [],
});

function useDebounced<T>(value: T, ms = 300): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

export function RunWizard({
  projectId,
  mode,
  onClose,
  onSaved,
}: {
  projectId: string;
  mode: WizardMode;
  onClose: () => void;
  onSaved: (run: Run) => void;
}) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const run = mode.kind === "create" ? null : mode.run;
  const showDetails = mode.kind !== "selection";
  const showSelection = mode.kind !== "details";

  const [name, setName] = useState(run?.name ?? "");
  const [description, setDescription] = useState(run?.description ?? "");
  const [deadline, setDeadline] = useState(run?.deadline ?? "");
  // 4F: create mode has two steps; "assign" says who tests each case (case id -> user id).
  const [step, setStep] = useState<"cases" | "assign">("cases");
  const [assignments, setAssignments] = useState<Record<string, string>>({});
  const [planId, setPlanId] = useState(
    mode.kind === "create" ? (mode.planId ?? "") : "",
  );
  const plans = usePlans(projectId);
  const suites = useSuites(projectId).data ?? [];
  const [selection, setSelection] = useState<Selection>(() => ({
    mode: run?.selection_mode ?? "all",
    filter: { ...emptyFilter(), ...(run?.selection_filter ?? {}) },
    case_ids: mode.kind === "selection" ? mode.caseIds : [],
  }));
  const allCases = useAllCases(projectId, mode.kind === "create");

  const debounced = useDebounced(selection);
  const preview = useQuery({
    queryKey: ["run-preview", projectId, debounced],
    queryFn: () =>
      api<{ count: number; case_ids: string[] }>(`/projects/${projectId}/runs/preview`, {
        method: "POST",
        body: debounced,
      }),
    enabled:
      showSelection &&
      !(debounced.mode === "manual" && debounced.case_ids.length === 0),
    retry: false,
  });
  const count =
    selection.mode === "manual"
      ? selection.case_ids.length
      : preview.data?.count;
  // The cases going into the run, for the Assign step.
  const runCaseIds = useMemo(
    () =>
      selection.mode === "manual"
        ? selection.case_ids
        : debounced === selection
          ? (preview.data?.case_ids ?? [])
          : [],
    [selection, debounced, preview.data],
  );
  const runCases = useMemo(() => {
    const byId = new Map((allCases.data ?? []).map((c) => [c.id, c]));
    return runCaseIds.flatMap((id) => byId.get(id) ?? []);
  }, [runCaseIds, allCases.data]);
  const previewCurrent =
    selection.mode === "manual" || (debounced === selection && !preview.isFetching);

  const save = useMutation({
    mutationFn: async () => {
      if (mode.kind === "create") {
        return api<Run>(`/projects/${projectId}/runs`, {
          method: "POST",
          body: {
            name,
            description,
            deadline: deadline || null,
            selection,
            assignee_id: null,
            plan_id: planId || null,
            // Only cases still in the selection (it may have changed after assigning).
            assignments: runCaseIds
              .filter((id) => assignments[id])
              .map((id) => ({ case_id: id, assignee_id: assignments[id] })),
          },
        });
      }
      if (mode.kind === "details") {
        return api<Run>(`/runs/${mode.run.id}`, {
          method: "PATCH",
          body: { name, description, deadline: deadline || null },
        });
      }
      return api<Run>(`/runs/${mode.run.id}/selection`, {
        method: "POST",
        body: selection,
      });
    },
    onSuccess: (saved) => {
      queryClient.invalidateQueries({ queryKey: keys.runs(projectId) });
      queryClient.invalidateQueries({ queryKey: keys.plans(projectId) });
      if (saved.plan_id)
        queryClient.invalidateQueries({ queryKey: keys.plan(saved.plan_id) });
      queryClient.setQueryData(keys.run(saved.id), saved);
      queryClient.invalidateQueries({ queryKey: keys.runCases(saved.id) });
      queryClient.invalidateQueries({ queryKey: keys.activity(projectId) });
      toast(
        mode.kind === "create"
          ? `${saved.key} created with ${saved.total} test cases`
          : `${saved.key} saved`,
      );
      onSaved(saved);
    },
  });

  function submit(e: FormEvent) {
    e.preventDefault();
    save.mutate();
  }

  const title =
    mode.kind === "create"
      ? "New test run"
      : mode.kind === "details"
        ? `Edit ${mode.run.key}`
        : `Change selection of ${mode.run.key}`;
  const canSave =
    (!showDetails || !!name.trim()) &&
    (!showSelection || (count ?? 0) > 0) &&
    (mode.kind !== "create" || !Object.keys(assignments).length || previewCurrent);
  const assigned = runCaseIds.filter((id) => assignments[id]).length;

  return (
    <Drawer
      open
      wide={showSelection ? "xl" : false}
      onOpenChange={(o) => !o && onClose()}
      title={title}
      description={
        mode.kind === "selection"
          ? "Saving takes a fresh snapshot. Cases that already have results stay in the run; untested cases move to their latest version."
          : undefined
      }
      footer={
        <>
          {showSelection && (
            <span
              className="mr-auto self-center text-sm text-muted"
              aria-live="polite"
            >
              {preview.isFetching && selection.mode !== "manual" ? (
                <Spinner className="size-4" />
              ) : count === undefined ? null : (
                <>
                  <span className="font-semibold text-fg">{count}</span> test
                  case{count === 1 ? "" : "s"} selected
                </>
              )}
            </span>
          )}
          {mode.kind === "create" && step === "assign" ? (
            <Button variant="secondary" onClick={() => setStep("cases")}>
              Back
            </Button>
          ) : (
            <Button variant="secondary" onClick={onClose}>
              Cancel
            </Button>
          )}
          {mode.kind === "create" && step === "cases" && (
            <Button
              variant="secondary"
              disabled={!name.trim() || !(count ?? 0) || !previewCurrent || allCases.isPending}
              onClick={() => setStep("assign")}
            >
              Next: assign testers
              {assigned ? ` (${assigned} assigned)` : ""}
            </Button>
          )}
          <Button
            type="submit"
            form="run-wizard"
            loading={save.isPending}
            disabled={!canSave}
          >
            {mode.kind === "create" ? "Create test run" : "Save"}
          </Button>
        </>
      }
    >
      <form id="run-wizard" onSubmit={submit} className="space-y-6">
        <FormError message={save.error ? errorText(save.error) : null} />
        {mode.kind === "create" && (
          <ol className="flex gap-2 text-sm" aria-label="Steps">
            {(
              [
                ["cases", "1. Details and cases"],
                ["assign", "2. Assign testers (optional)"],
              ] as const
            ).map(([key, label]) => (
              <li
                key={key}
                aria-current={step === key ? "step" : undefined}
                className={clsx(
                  "rounded-full px-3 py-1",
                  step === key ? "bg-brand-soft font-medium text-brand" : "text-muted",
                )}
              >
                {label}
              </li>
            ))}
          </ol>
        )}
        {mode.kind === "create" && step === "assign" && (
          <AssignTable
            projectId={projectId}
            cases={runCases}
            suites={suites}
            assignments={assignments}
            onChange={setAssignments}
          />
        )}
        {showDetails && step === "cases" && (
          <div className="space-y-4">
            <Field label="Name" htmlFor="run-name">
              <Input
                id="run-name"
                autoFocus
                required
                maxLength={200}
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="e.g. Release 4.2 regression"
              />
            </Field>
            <Field label="Description" htmlFor="run-description">
              <Textarea
                id="run-description"
                maxLength={5000}
                value={description}
                onChange={(e) => setDescription(e.target.value)}
              />
            </Field>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field
                label="Deadline"
                htmlFor="run-deadline"
                hint="Optional. Used for the burndown chart."
              >
                <Input
                  id="run-deadline"
                  type="date"
                  // No past days. An overdue run may keep the deadline it already has.
                  min={
                    run?.deadline && run.deadline < todayLocal()
                      ? run.deadline
                      : todayLocal()
                  }
                  value={deadline}
                  onChange={(e) => setDeadline(e.target.value)}
                />
              </Field>
              {mode.kind === "create" && !!plans.data?.length && (
                <Field
                  label="Test plan"
                  htmlFor="run-plan"
                  hint="Optional. Groups this run with others, such as one release."
                >
                  <Select
                    id="run-plan"
                    value={planId}
                    onChange={(e) => setPlanId(e.target.value)}
                  >
                    <option value="">No plan</option>
                    {plans.data.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.key} · {p.name}
                      </option>
                    ))}
                  </Select>
                </Field>
              )}
            </div>
          </div>
        )}
        {showSelection && step === "cases" && (
          <SelectionEditor
            projectId={projectId}
            value={selection}
            onChange={setSelection}
          />
        )}
      </form>
    </Drawer>
  );
}

const MODES: {
  mode: Selection["mode"];
  icon: typeof ListChecks;
  title: string;
  text: string;
}[] = [
  {
    mode: "all",
    icon: ListChecks,
    title: "All test cases",
    text: "Every case in the project right now.",
  },
  {
    mode: "filter",
    icon: Filter,
    title: "By filter",
    text: "Suites, sections, types or priorities.",
  },
  {
    mode: "manual",
    icon: MousePointerClick,
    title: "Pick cases",
    text: "Choose individual test cases.",
  },
];

function SelectionEditor({
  projectId,
  value,
  onChange,
}: {
  projectId: string;
  value: Selection;
  onChange: (s: Selection) => void;
}) {
  const suites = useSuites(projectId).data ?? [];
  return (
    <fieldset className="space-y-4">
      <legend className="mb-2 text-sm font-semibold">
        Test cases in this run
      </legend>
      <div
        className="grid gap-2 sm:grid-cols-3"
        role="radiogroup"
        aria-label="How to choose test cases"
      >
        {MODES.map(({ mode, icon: Icon, title, text }) => (
          <button
            key={mode}
            type="button"
            role="radio"
            aria-checked={value.mode === mode}
            onClick={() => onChange({ ...value, mode })}
            className={clsx(
              "flex items-start gap-2.5 rounded-lg border p-3 text-left",
              value.mode === mode
                ? "border-brand bg-brand-soft ring-1 ring-brand"
                : "border-border hover:bg-surface-2",
            )}
          >
            <Icon
              className={clsx(
                "mt-0.5 size-4 shrink-0",
                value.mode === mode ? "text-brand" : "text-muted",
              )}
            />
            <span>
              <span className="block text-sm font-medium">{title}</span>
              <span className="block text-xs text-muted">{text}</span>
            </span>
          </button>
        ))}
      </div>
      <p className="text-xs text-muted">
        The run keeps the cases chosen now. Cases added to the project later
        don't join it unless you change the selection.
      </p>
      {value.mode === "filter" && (
        <FilterEditor
          suites={suites}
          value={value.filter}
          onChange={(filter) => onChange({ ...value, filter })}
        />
      )}
      {value.mode === "manual" && (
        <PickCases
          projectId={projectId}
          suites={suites}
          value={value.case_ids}
          onChange={(case_ids) => onChange({ ...value, case_ids })}
        />
      )}
    </fieldset>
  );
}

function PickCases({
  projectId,
  suites,
  value,
  onChange,
}: {
  projectId: string;
  suites: Suite[];
  value: string[];
  onChange: (ids: string[]) => void;
}) {
  const { data: cases, isPending } = useAllCases(projectId);
  if (isPending) return <Spinner className="size-5" />;
  return (
    <CasePickTable
      cases={cases ?? []}
      suites={suites}
      value={value}
      onChange={onChange}
    />
  );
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
        "rounded-full border px-3 py-1 text-sm",
        active
          ? "border-brand bg-brand-soft text-brand"
          : "border-border hover:bg-surface-2",
      )}
    >
      {children}
    </button>
  );
}

function FilterEditor({
  suites,
  value,
  onChange,
}: {
  suites: Suite[];
  value: SelectionFilter;
  onChange: (f: SelectionFilter) => void;
}) {
  const types = useCaseTypes().data ?? [];
  return (
    <div className="space-y-4 rounded-lg border border-border p-4">
      <div>
        <p className="mb-1 text-sm font-medium">Suites and sections</p>
        <p className="mb-2 text-xs text-muted">
          None ticked means every suite.
        </p>
        <ul className="max-h-64 space-y-1 overflow-y-auto">
          {suites.map((suite) => {
            const whole = value.suite_ids.includes(suite.id);
            return (
              <li key={suite.id}>
                <label className="flex items-center gap-2 text-sm font-medium">
                  <Checkbox
                    checked={whole}
                    onChange={() =>
                      onChange({
                        ...value,
                        suite_ids: toggle(value.suite_ids, suite.id),
                        section_ids: value.section_ids.filter(
                          (id) => !suite.sections.some((s) => s.id === id),
                        ),
                      })
                    }
                  />
                  {suite.name}{" "}
                  <span className="font-normal text-muted">
                    ({suite.case_count})
                  </span>
                </label>
                <ul className="mt-1 ml-6 space-y-1">
                  {suite.sections.map((section) => (
                    <li key={section.id}>
                      <label
                        className={clsx(
                          "flex items-center gap-2 text-sm",
                          whole && "text-muted",
                        )}
                      >
                        <Checkbox
                          disabled={whole}
                          checked={
                            whole || value.section_ids.includes(section.id)
                          }
                          onChange={() =>
                            onChange({
                              ...value,
                              section_ids: toggle(
                                value.section_ids,
                                section.id,
                              ),
                            })
                          }
                        />
                        {section.name}{" "}
                        <span className="text-muted">
                          ({section.case_count})
                        </span>
                      </label>
                    </li>
                  ))}
                </ul>
              </li>
            );
          })}
        </ul>
      </div>
      <div>
        <p className="mb-2 text-sm font-medium">Priority</p>
        <div className="flex flex-wrap gap-2">
          {PRIORITIES.map((p) => (
            <Chip
              key={p.value}
              active={value.priorities.includes(p.value)}
              onClick={() =>
                onChange({
                  ...value,
                  priorities: toggle<Priority>(value.priorities, p.value),
                })
              }
            >
              {p.label}
            </Chip>
          ))}
        </div>
      </div>
      <div>
        <p className="mb-2 text-sm font-medium">Type</p>
        <div className="flex flex-wrap gap-2">
          {types.map((t) => (
            <Chip
              key={t.id}
              active={value.type_ids.includes(t.id)}
              onClick={() =>
                onChange({ ...value, type_ids: toggle(value.type_ids, t.id) })
              }
            >
              {t.name}
            </Chip>
          ))}
        </div>
      </div>
    </div>
  );
}

export function CasePicker({
  projectId,
  suites,
  value,
  onChange,
}: {
  projectId: string;
  suites: Suite[];
  value: string[];
  onChange: (ids: string[]) => void;
}) {
  const { data: cases, isPending } = useAllCases(projectId);
  const [open, setOpen] = useState<Set<string>>(new Set());
  const [q, setQ] = useState("");
  const chosen = useMemo(() => new Set(value), [value]);
  const bySection = useMemo(() => {
    const map = new Map<string, NonNullable<typeof cases>>();
    const term = q.trim().toLowerCase();
    for (const c of cases ?? []) {
      if (
        term &&
        !c.title.toLowerCase().includes(term) &&
        !c.key.toLowerCase().includes(term)
      )
        continue;
      map.set(c.section_id, [...(map.get(c.section_id) ?? []), c]);
    }
    return map;
  }, [cases, q]);

  if (isPending) return <Spinner className="size-5" />;

  function setMany(ids: string[], on: boolean) {
    const next = new Set(chosen);
    ids.forEach((id) => (on ? next.add(id) : next.delete(id)));
    onChange([...next]);
  }

  return (
    <div className="rounded-lg border border-border">
      <div className="flex items-center gap-2 border-b border-border p-2">
        <Input
          className="h-9 flex-1"
          aria-label="Filter cases"
          placeholder="Filter by title or key"
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
        <Button
          size="sm"
          variant="ghost"
          onClick={() =>
            setMany(
              (cases ?? []).map((c) => c.id),
              true,
            )
          }
        >
          Select all
        </Button>
        <Button size="sm" variant="ghost" onClick={() => onChange([])}>
          Clear
        </Button>
      </div>
      <ul className="max-h-96 overflow-y-auto p-2">
        {suites.map((suite) => {
          const suiteCases = suite.sections.flatMap(
            (s) => bySection.get(s.id) ?? [],
          );
          if (!suiteCases.length) return null;
          const all = suiteCases.every((c) => chosen.has(c.id));
          const some = !all && suiteCases.some((c) => chosen.has(c.id));
          const expanded = open.has(suite.id) || !!q.trim();
          return (
            <li key={suite.id} className="py-0.5">
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  aria-label={`${expanded ? "Collapse" : "Expand"} ${suite.name}`}
                  onClick={() =>
                    setOpen((o) => new Set(toggle([...o], suite.id)))
                  }
                  className="rounded p-0.5 text-muted hover:bg-surface-2"
                >
                  <ChevronDown
                    className={clsx(
                      "size-4 transition-transform",
                      !expanded && "-rotate-90",
                    )}
                  />
                </button>
                <label className="flex items-center gap-2 text-sm font-medium">
                  <Checkbox
                    checked={all}
                    ref={(el) => {
                      if (el) el.indeterminate = some;
                    }}
                    onChange={() =>
                      setMany(
                        suiteCases.map((c) => c.id),
                        !all,
                      )
                    }
                  />
                  {suite.name}
                  <span className="font-normal text-muted">
                    ({suiteCases.filter((c) => chosen.has(c.id)).length}/
                    {suiteCases.length})
                  </span>
                </label>
              </div>
              {expanded && (
                <ul className="ml-7">
                  {suite.sections.map((section) => {
                    const sectionCases = bySection.get(section.id) ?? [];
                    if (!sectionCases.length) return null;
                    const allIn = sectionCases.every((c) => chosen.has(c.id));
                    return (
                      <li key={section.id} className="py-0.5">
                        <label className="flex items-center gap-2 text-sm text-muted">
                          <Checkbox
                            checked={allIn}
                            onChange={() =>
                              setMany(
                                sectionCases.map((c) => c.id),
                                !allIn,
                              )
                            }
                          />
                          {section.name}
                        </label>
                        <ul className="ml-6">
                          {sectionCases.map((c) => (
                            <li key={c.id}>
                              <label className="flex items-center gap-2 py-0.5 text-sm">
                                <Checkbox
                                  checked={chosen.has(c.id)}
                                  onChange={() =>
                                    setMany([c.id], !chosen.has(c.id))
                                  }
                                />
                                <span className="w-14 shrink-0 text-xs text-muted">
                                  {c.key}
                                </span>
                                <span className="truncate">{c.title}</span>
                              </label>
                            </li>
                          ))}
                        </ul>
                      </li>
                    );
                  })}
                </ul>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}
