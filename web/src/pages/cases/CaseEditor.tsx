import { useMutation, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import {
  ArrowDown,
  ArrowUp,
  ChevronDown,
  Plus,
  RotateCcw,
  Trash2,
} from "lucide-react";
import {
  useEffect,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
} from "react";

import { api, ApiError, errorText } from "../../api/client";
import {
  keys,
  useApplicableFields,
  useCaseTypes,
  useFieldSets,
} from "../../api/hooks";
import type {
  CaseDetail,
  CustomValues,
  Priority,
  Section,
  Suite,
} from "../../api/types";
import {
  compactValues,
  CustomFieldsForm,
  missingRequired,
} from "../../components/CustomFields";
import { RichTextEditor } from "../../components/RichText";
import { Button } from "../../components/ui/Button";
import { Drawer } from "../../components/ui/Drawer";
import { Field, FormError } from "../../components/ui/Field";
import { Checkbox, Input, Select } from "../../components/ui/Input";
import { useToast } from "../../components/ui/Toast";
import { CaseFiles, PendingFiles, uploadCaseFiles } from "./CaseFiles";
import { PRIORITIES } from "./Priority";

export type EditorMode =
  | { kind: "create"; suiteId?: string; sectionId?: string }
  | { kind: "edit"; testCase: CaseDetail };

interface StepRow {
  key: number;
  instruction: string;
  expected: string;
}

interface Props {
  projectId: string;
  suites: Suite[];
  mode: EditorMode;
  onClose: () => void;
  onSaved: (saved: CaseDetail) => void;
}

interface FormState {
  title: string;
  suite_id: string;
  section_id: string;
  type_id: string;
  priority: Priority;
  estimate: string;
  preconditions: string;
  external_id: string;
  automation_id: string;
  is_automated: boolean;
  user_story: string;
  /** Comma-separated, as typed. */
  references: string;
  field_set_id: string;
  custom_values: CustomValues;
}

let stepKey = 0;
const toRows = (
  steps: { instruction: string; expected: string }[],
): StepRow[] =>
  steps.map((s) => ({
    key: ++stepKey,
    instruction: s.instruction,
    expected: s.expected,
  }));
const blankSteps = () => toRows([{ instruction: "", expected: "" }]);
const stepsJson = (rows: StepRow[]) =>
  JSON.stringify(
    rows.map(({ instruction, expected }) => ({ instruction, expected })),
  );

function suiteOfSection(suites: Suite[], sectionId?: string) {
  return suites.find((s) => s.sections.some((x) => x.id === sectionId))?.id;
}

export function CaseEditor({
  projectId,
  suites,
  mode,
  onClose,
  onSaved,
}: Props) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const { data: types = [] } = useCaseTypes();
  const existing = mode.kind === "edit" ? mode.testCase : null;
  const titleRef = useRef<HTMLInputElement>(null);

  // The starting point for "dirty" and Reset. For a new case the type defaults to Functional once types load.
  const [baseline, setBaseline] = useState<FormState>(() => {
    const createSection = mode.kind === "create" ? mode.sectionId : undefined;
    const suiteId =
      existing?.suite_id ??
      suiteOfSection(suites, createSection) ??
      (mode.kind === "create" ? mode.suiteId : undefined) ??
      suites.find((s) => s.sections.length)?.id ??
      suites[0]?.id ??
      "";
    const sectionId =
      existing?.section_id ??
      createSection ??
      suites.find((s) => s.id === suiteId)?.sections[0]?.id ??
      "";
    return {
      title: existing?.title ?? "",
      suite_id: suiteId,
      section_id: sectionId,
      type_id: existing?.type_id ?? "",
      priority: existing?.priority ?? "medium",
      estimate: existing?.estimate_minutes?.toString() ?? "",
      preconditions: existing?.preconditions ?? "",
      external_id: existing?.external_id ?? "",
      automation_id: existing?.automation_id ?? "",
      is_automated: existing?.is_automated ?? false,
      user_story: existing?.user_story ?? "",
      references: existing?.references.join(", ") ?? "",
      field_set_id: existing?.field_set_id ?? "",
      custom_values: existing?.custom_values ?? {},
    };
  });
  const [form, setForm] = useState<FormState>(baseline);
  const baselineSteps = useRef(
    existing?.steps.length
      ? existing.steps
      : [{ instruction: "", expected: "" }],
  );
  const [steps, setSteps] = useState<StepRow[]>(() =>
    toRows(baselineSteps.current),
  );
  const [pendingFiles, setPendingFiles] = useState<File[]>([]);
  const [showAdvanced, setShowAdvanced] = useState(
    !!(
      existing?.external_id ||
      existing?.automation_id ||
      existing?.references.length
    ),
  );

  useEffect(() => {
    if (existing || !types.length || baseline.type_id) return;
    const functional =
      types.find((t) => t.name.toLowerCase() === "functional")?.id ?? "";
    if (!functional) return;
    setBaseline((b) => ({ ...b, type_id: functional }));
    setForm((f) => (f.type_id ? f : { ...f, type_id: functional }));
  }, [existing, types, baseline.type_id]);

  const set = <K extends keyof FormState>(field: K, value: FormState[K]) =>
    setForm((f) => ({ ...f, [field]: value }));
  const { data: fieldSets = [] } = useFieldSets();
  const customFields = useApplicableFields(
    "case",
    projectId,
    form.field_set_id || null,
  );
  const missing = missingRequired(customFields, form.custom_values);
  const sectionsOfSuite: Section[] =
    suites.find((s) => s.id === form.suite_id)?.sections ?? [];

  const dirty =
    JSON.stringify(form) !== JSON.stringify(baseline) ||
    stepsJson(steps) !== JSON.stringify(baselineSteps.current) ||
    pendingFiles.length > 0;

  const save = useMutation({
    mutationFn: async (_another: boolean) => {
      const body = {
        title: form.title,
        section_id: form.section_id,
        type_id: form.type_id || null,
        priority: form.priority,
        estimate_minutes: form.estimate === "" ? null : Number(form.estimate),
        preconditions: form.preconditions,
        steps: steps.map(({ instruction, expected }) => ({
          instruction,
          expected,
        })),
        external_id: form.external_id,
        automation_id: form.automation_id,
        is_automated: form.is_automated,
        user_story: form.user_story,
        references: form.references
          .split(",")
          .map((r) => r.trim())
          .filter(Boolean),
        ...customBody(),
      };
      const saved = existing
        ? await api<CaseDetail>(`/cases/${existing.id}`, {
            method: "PATCH",
            body: { ...body, version_no: existing.version_no },
          })
        : await api<CaseDetail>(`/projects/${projectId}/cases`, {
            method: "POST",
            body,
          });
      const failed = pendingFiles.length
        ? await uploadCaseFiles(saved.id, pendingFiles)
        : [];
      return { saved, failed };
    },
    onSuccess: ({ saved, failed }, another) => {
      queryClient.setQueryData(keys.testCase(saved.id), saved);
      queryClient.invalidateQueries({ queryKey: keys.cases(projectId) });
      queryClient.invalidateQueries({ queryKey: keys.suites(projectId) });
      queryClient.invalidateQueries({ queryKey: keys.versions(saved.id) });
      queryClient.invalidateQueries({
        queryKey: keys.attachments("case", saved.id),
      });
      toast(
        existing
          ? `${saved.key} saved (version ${saved.version_no})`
          : `${saved.key} created`,
      );
      if (failed.length)
        toast(
          `${saved.key} was saved, but these files didn't upload: ${failed.join(", ")}`,
          "error",
        );
      if (another) {
        // Keep where the case goes and how it's classified; clear what it says.
        const next = {
          ...form,
          title: "",
          estimate: "",
          preconditions: "",
          external_id: "",
          automation_id: "",
          user_story: "",
          references: "",
          custom_values: {},
        };
        setBaseline(next);
        setForm(next);
        baselineSteps.current = [{ instruction: "", expected: "" }];
        setSteps(blankSteps());
        setPendingFiles([]);
        save.reset();
        titleRef.current?.focus();
        return;
      }
      onSaved(saved);
    },
  });
  const conflict =
    save.error instanceof ApiError &&
    save.error.status === 409 &&
    /changed by someone else/.test(errorText(save.error));

  /** Only the values of fields that apply, and (when editing) only if something changed, so an
   * unrelated edit isn't blocked by a field made required later. */
  function customBody() {
    const applicable = new Set(customFields.map((f) => f.id));
    const values = compactValues(
      Object.fromEntries(
        Object.entries(form.custom_values).filter(([id]) => applicable.has(id)),
      ),
    );
    const setChanged = form.field_set_id !== baseline.field_set_id;
    const valuesChanged =
      JSON.stringify(form.custom_values) !==
      JSON.stringify(baseline.custom_values);
    if (existing && !setChanged && !valuesChanged) return {};
    return { field_set_id: form.field_set_id || null, custom_values: values };
  }

  function close() {
    if (dirty && !window.confirm("Discard your unsaved changes?")) return;
    onClose();
  }

  function reset() {
    if (dirty && !window.confirm("Undo all changes in this form?")) return;
    setForm(baseline);
    setSteps(toRows(baselineSteps.current));
    setPendingFiles([]);
    save.reset();
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    save.mutate(false);
  }

  function updateStep(key: number, patch: Partial<StepRow>) {
    setSteps((all) => all.map((s) => (s.key === key ? { ...s, ...patch } : s)));
  }

  function moveStep(index: number, delta: number) {
    setSteps((all) => {
      const next = [...all];
      const [item] = next.splice(index, 1);
      next.splice(index + delta, 0, item);
      return next;
    });
  }

  // Required custom fields only block a save that sends custom values (see customBody).
  const blockedBy =
    missing.length && (!existing || "custom_values" in customBody())
      ? missing
      : [];
  const canSave =
    !!form.title.trim() && !!form.section_id && blockedBy.length === 0;

  return (
    <Drawer
      open
      wide
      onOpenChange={(o) => !o && close()}
      title={existing ? `Edit ${existing.key}` : "New test case"}
      description={
        existing
          ? `Saving creates version ${existing.version_no + 1}. Earlier versions stay in History.`
          : undefined
      }
      footer={
        <>
          {blockedBy.length > 0 && (
            <span className="mr-auto text-xs text-muted">
              Fill in {blockedBy.join(", ")} to save.
            </span>
          )}
          <Button variant="secondary" onClick={close}>
            Cancel
          </Button>
          <Button variant="secondary" onClick={reset} disabled={!dirty}>
            <RotateCcw className="size-4" /> Reset
          </Button>
          {!existing && (
            <Button
              variant="secondary"
              loading={save.isPending && save.variables === true}
              disabled={!canSave || save.isPending}
              onClick={() => save.mutate(true)}
            >
              <Plus className="size-4" /> Save &amp; add another
            </Button>
          )}
          <Button
            type="submit"
            form="case-editor"
            loading={save.isPending && save.variables === false}
            disabled={!canSave || save.isPending}
          >
            {existing ? "Save changes" : "Create test case"}
          </Button>
        </>
      }
    >
      <form id="case-editor" onSubmit={submit} className="space-y-5">
        <FormError message={save.error ? errorText(save.error) : null} />
        {conflict && (
          <p className="text-sm">
            <button
              type="button"
              className="font-medium text-brand underline"
              onClick={() => {
                queryClient.invalidateQueries({
                  queryKey: keys.testCase(existing!.id),
                });
                onClose();
              }}
            >
              Close and reload the latest version
            </button>{" "}
            (copy anything you want to keep first).
          </p>
        )}
        <Field label="Title" htmlFor="case-title">
          <Input
            id="case-title"
            ref={titleRef}
            autoFocus
            required
            maxLength={500}
            value={form.title}
            onChange={(e) => set("title", e.target.value)}
            placeholder="e.g. Create a task with a due date"
          />
        </Field>

        <div className="grid gap-4 sm:grid-cols-2">
          <PlacePicker
            kind="suite"
            label="Suite"
            value={form.suite_id}
            options={suites}
            onChange={(id) => {
              const first =
                suites.find((s) => s.id === id)?.sections[0]?.id ?? "";
              setForm((f) => ({ ...f, suite_id: id, section_id: first }));
            }}
            create={async (name) => {
              const suite = await api<Suite>(`/projects/${projectId}/suites`, {
                method: "POST",
                body: { name },
              });
              await queryClient.invalidateQueries({
                queryKey: keys.suites(projectId),
              });
              setForm((f) => ({ ...f, suite_id: suite.id, section_id: "" }));
            }}
          />
          <PlacePicker
            kind="section"
            label="Section"
            value={form.section_id}
            options={sectionsOfSuite}
            disabledReason={form.suite_id ? undefined : "Choose a suite first"}
            emptyText={
              form.suite_id
                ? "This suite has no sections yet. Add one."
                : undefined
            }
            onChange={(id) => set("section_id", id)}
            create={async (name) => {
              const section = await api<Section>(
                `/suites/${form.suite_id}/sections`,
                { method: "POST", body: { name } },
              );
              await queryClient.invalidateQueries({
                queryKey: keys.suites(projectId),
              });
              set("section_id", section.id);
            }}
          />
        </div>

        <div className="grid gap-4 sm:grid-cols-3">
          <Field label="Type" htmlFor="case-type">
            <Select
              id="case-type"
              value={form.type_id}
              onChange={(e) => set("type_id", e.target.value)}
            >
              <option value="">None</option>
              {types.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="Priority" htmlFor="case-priority">
            <Select
              id="case-priority"
              value={form.priority}
              onChange={(e) => set("priority", e.target.value as Priority)}
            >
              {PRIORITIES.map((p) => (
                <option key={p.value} value={p.value}>
                  {p.label}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="Estimate (minutes)" htmlFor="case-estimate">
            <Input
              id="case-estimate"
              type="number"
              min={0}
              max={100000}
              value={form.estimate}
              onChange={(e) => set("estimate", e.target.value)}
            />
          </Field>
        </div>

        <div className="grid gap-4 sm:grid-cols-3">
          <Field label="Automated" htmlFor="case-automated">
            <label className="flex h-9 items-center gap-2 text-sm">
              <Checkbox
                id="case-automated"
                checked={form.is_automated}
                onChange={(e) => set("is_automated", e.target.checked)}
              />
              <span aria-hidden>{form.is_automated ? "Yes" : "No"}</span>
            </label>
          </Field>
          <div className="sm:col-span-2">
            <Field
              label="User story"
              htmlFor="case-user-story"
              hint="The story this case tests: a ticket ID or a link."
            >
              <Input
                id="case-user-story"
                maxLength={1000}
                placeholder="e.g. JIRA-123 or https://…"
                value={form.user_story}
                onChange={(e) => set("user_story", e.target.value)}
              />
            </Field>
          </div>
        </div>

        <div>
          <p className="mb-1.5 text-sm font-medium">Preconditions</p>
          <RichTextEditor
            projectId={projectId}
            label="Preconditions"
            value={form.preconditions}
            onChange={(html) => set("preconditions", html)}
            placeholder="The scenario and what must be true before starting. Paste screenshots here."
            compact
          />
        </div>

        <div>
          <div className="mb-2 flex items-center justify-between">
            <p className="text-sm font-medium">Steps</p>
            <span className="text-xs text-muted">
              Empty steps are dropped when you save.
            </span>
          </div>
          <div className="overflow-hidden rounded-md border border-border">
            <div className="grid grid-cols-[2rem_1fr_1fr_4.5rem] gap-2 border-b border-border bg-surface-2 px-2 py-1.5 text-xs font-semibold text-muted">
              <span>#</span>
              <span>Step</span>
              <span>Expected result</span>
              <span />
            </div>
            {steps.map((step, i) => (
              <div
                key={step.key}
                className="grid grid-cols-[2rem_1fr_1fr_4.5rem] items-start gap-2 border-b border-border px-2 py-2 last:border-b-0"
              >
                <span className="pt-2 text-sm text-muted tabular-nums">
                  {i + 1}
                </span>
                <RichTextEditor
                  compact
                  projectId={projectId}
                  label={`Step ${i + 1}`}
                  value={step.instruction}
                  onChange={(html) =>
                    updateStep(step.key, { instruction: html })
                  }
                />
                <RichTextEditor
                  compact
                  projectId={projectId}
                  label={`Expected result ${i + 1}`}
                  value={step.expected}
                  onChange={(html) => updateStep(step.key, { expected: html })}
                />
                <div className="flex flex-wrap gap-0.5 pt-1">
                  <IconButton
                    label={`Move step ${i + 1} up`}
                    disabled={i === 0}
                    onClick={() => moveStep(i, -1)}
                  >
                    <ArrowUp className="size-3.5" />
                  </IconButton>
                  <IconButton
                    label={`Move step ${i + 1} down`}
                    disabled={i === steps.length - 1}
                    onClick={() => moveStep(i, 1)}
                  >
                    <ArrowDown className="size-3.5" />
                  </IconButton>
                  <IconButton
                    label={`Remove step ${i + 1}`}
                    onClick={() =>
                      setSteps((all) => all.filter((s) => s.key !== step.key))
                    }
                  >
                    <Trash2 className="size-3.5" />
                  </IconButton>
                </div>
              </div>
            ))}
          </div>
          <Button
            size="sm"
            variant="secondary"
            className="mt-2"
            onClick={() => setSteps((all) => [...all, ...blankSteps()])}
          >
            <Plus className="size-4" /> Add step
          </Button>
        </div>

        {(customFields.length > 0 || fieldSets.length > 0) && (
          <section aria-labelledby="case-additional" className="space-y-4">
            <div className="flex flex-wrap items-end justify-between gap-3 border-b border-border pb-2">
              <h3 id="case-additional" className="text-sm font-semibold">
                Additional fields
              </h3>
              {fieldSets.length > 0 && (
                <label className="flex items-center gap-2 text-sm">
                  <span className="text-muted">Field set</span>
                  <Select
                    aria-label="Field set"
                    className="w-48"
                    value={form.field_set_id}
                    onChange={(e) => set("field_set_id", e.target.value)}
                  >
                    <option value="">None</option>
                    {fieldSets.map((fs) => (
                      <option key={fs.id} value={fs.id}>
                        {fs.name}
                      </option>
                    ))}
                  </Select>
                </label>
              )}
            </div>
            {customFields.length ? (
              <CustomFieldsForm
                fields={customFields}
                values={form.custom_values}
                projectId={projectId}
                idPrefix="case-cf"
                onChange={(values) => set("custom_values", values)}
              />
            ) : (
              <p className="text-sm text-muted">
                No additional fields for this case.
              </p>
            )}
          </section>
        )}

        <Collapsible
          title="Advanced"
          open={showAdvanced}
          onToggle={() => setShowAdvanced((o) => !o)}
        >
          <div className="grid gap-4 sm:grid-cols-2">
            <Field
              label="External ID"
              htmlFor="case-external-id"
              hint="An ID from another system, e.g. a requirement or ticket. Unique in this project."
            >
              <Input
                id="case-external-id"
                maxLength={200}
                value={form.external_id}
                onChange={(e) => set("external_id", e.target.value)}
              />
            </Field>
            <Field
              label="Automation ID"
              htmlFor="case-automation-id"
              hint="Links this case to an automated test, e.g. a Playwright test title. Unique in this project."
            >
              <Input
                id="case-automation-id"
                maxLength={200}
                value={form.automation_id}
                onChange={(e) => set("automation_id", e.target.value)}
              />
            </Field>
            <div className="sm:col-span-2">
              <Field
                label="References"
                htmlFor="case-references"
                hint="Requirement keys (like MM-Q4), requirement External IDs or ticket IDs, separated by commas. A matching requirement links this case."
              >
                <Input
                  id="case-references"
                  value={form.references}
                  placeholder="e.g. MM-Q4, AB#1234"
                  onChange={(e) => set("references", e.target.value)}
                />
              </Field>
            </div>
          </div>
        </Collapsible>

        <div>
          <p className="mb-1.5 text-sm font-medium">Files</p>
          {existing ? (
            <>
              <CaseFiles caseId={existing.id} canEdit />
              <p className="mt-1 text-xs text-muted">
                Files are added and removed straight away; they aren't part of
                the case's versions.
              </p>
            </>
          ) : (
            <PendingFiles files={pendingFiles} onChange={setPendingFiles} />
          )}
        </div>
      </form>
    </Drawer>
  );
}

function Collapsible({
  title,
  open,
  onToggle,
  children,
}: {
  title: string;
  open: boolean;
  onToggle: () => void;
  children: ReactNode;
}) {
  return (
    <div className="border-t border-border pt-3">
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={open}
        className="flex w-full items-center gap-1.5 text-sm font-medium"
      >
        <ChevronDown
          className={clsx(
            "size-4 text-muted transition-transform",
            !open && "-rotate-90",
          )}
        />
        {title}
      </button>
      {open && <div className="mt-3">{children}</div>}
    </div>
  );
}

/** A suite or section dropdown with "+ New" to create one without leaving the form. */
function PlacePicker({
  kind,
  label,
  value,
  options,
  onChange,
  create,
  disabledReason,
  emptyText,
}: {
  kind: "suite" | "section";
  label: string;
  value: string;
  options: { id: string; name: string }[];
  onChange: (id: string) => void;
  create: (name: string) => Promise<void>;
  disabledReason?: string;
  emptyText?: string;
}) {
  const [adding, setAdding] = useState(false);
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const id = `case-${kind}`;

  async function add() {
    if (!name.trim()) return;
    setBusy(true);
    setError(null);
    try {
      await create(name.trim());
      setAdding(false);
      setName("");
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-1.5">
      <label
        htmlFor={adding ? `${id}-new` : id}
        className="block text-sm font-medium"
      >
        {label}
      </label>
      {adding ? (
        <div className="flex gap-2">
          <Input
            id={`${id}-new`}
            autoFocus
            maxLength={200}
            placeholder={`New ${kind} name`}
            value={name}
            onChange={(e) => setName(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                void add();
              }
              if (e.key === "Escape") {
                e.preventDefault();
                e.stopPropagation();
                setAdding(false);
              }
            }}
          />
          <Button
            size="sm"
            className="h-10"
            loading={busy}
            disabled={!name.trim()}
            onClick={() => void add()}
          >
            Add
          </Button>
          <Button
            size="sm"
            variant="ghost"
            className="h-10"
            onClick={() => setAdding(false)}
          >
            Cancel
          </Button>
        </div>
      ) : (
        <div className="flex gap-2">
          <Select
            id={id}
            className="min-w-0 flex-1"
            required
            value={value}
            disabled={!!disabledReason || !options.length}
            onChange={(e) => onChange(e.target.value)}
          >
            {!options.length && (
              <option value="">{disabledReason ?? `No ${kind}s yet`}</option>
            )}
            {options.map((o) => (
              <option key={o.id} value={o.id}>
                {o.name}
              </option>
            ))}
          </Select>
          <Button
            size="sm"
            variant="secondary"
            className="h-10 shrink-0"
            disabled={!!disabledReason}
            aria-label={`New ${kind}`}
            onClick={() => {
              setError(null);
              setAdding(true);
            }}
          >
            <Plus className="size-4" /> New
          </Button>
        </div>
      )}
      {error ? (
        <p className="text-sm text-danger">{error}</p>
      ) : !adding && !options.length && emptyText ? (
        <p className="text-xs text-muted">{emptyText}</p>
      ) : null}
    </div>
  );
}

function IconButton({
  label,
  onClick,
  disabled,
  children,
}: {
  label: string;
  onClick: () => void;
  disabled?: boolean;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      disabled={disabled}
      onClick={onClick}
      className="rounded p-1 text-muted hover:bg-surface-2 hover:text-fg disabled:opacity-30"
    >
      {children}
    </button>
  );
}
