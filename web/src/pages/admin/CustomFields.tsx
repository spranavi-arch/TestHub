import { useMutation, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { ArrowDown, ArrowUp, Pencil, Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { useSearchParams } from "react-router";

import { api, errorText } from "../../api/client";
import {
  keys,
  useCustomFields,
  useFieldSets,
  useProjects,
} from "../../api/hooks";
import type {
  Choice,
  CustomField,
  FieldEntity,
  FieldType,
} from "../../api/types";
import { FIELD_TYPE_LABELS } from "../../components/CustomFields";
import { Badge } from "../../components/ui/Badge";
import { Button } from "../../components/ui/Button";
import { EmptyState } from "../../components/ui/EmptyState";
import { Field, FormError } from "../../components/ui/Field";
import { Checkbox, Input, Select, Textarea } from "../../components/ui/Input";
import { Modal } from "../../components/ui/Modal";
import { PageSpinner } from "../../components/ui/Spinner";
import { useToast } from "../../components/ui/Toast";
import { PageHeader } from "../PageHeader";

const TABS: { entity: FieldEntity; label: string }[] = [
  { entity: "case", label: "Test cases" },
  { entity: "result", label: "Results" },
];

export function AdminCustomFields() {
  const [params, setParams] = useSearchParams();
  const entity: FieldEntity =
    params.get("tab") === "result" ? "result" : "case";
  const { data, isPending } = useCustomFields(true);
  const { data: sets = [] } = useFieldSets();
  const { data: projects = [] } = useProjects();
  const [editing, setEditing] = useState<CustomField | "new" | null>(null);
  const queryClient = useQueryClient();
  const toast = useToast();

  const fields = (data ?? [])
    .filter((f) => f.entity === entity)
    .sort((a, b) => a.position - b.position);

  const reorder = useMutation({
    mutationFn: (ids: string[]) =>
      api("/admin/custom-fields/reorder", {
        method: "POST",
        body: { entity, ids },
      }),
    onSettled: () =>
      queryClient.invalidateQueries({ queryKey: keys.customFields }),
    onError: (e) => toast(errorText(e), "error"),
  });

  if (isPending) return <PageSpinner />;

  const move = (i: number, d: number) => {
    const ids = fields.map((f) => f.id);
    const [id] = ids.splice(i, 1);
    ids.splice(i + d, 0, id);
    reorder.mutate(ids);
  };
  const projectName = new Map(projects.map((p) => [p.id, p.name]));
  const setName = new Map(sets.map((s) => [s.id, s.name]));

  return (
    <div className="max-w-4xl">
      <PageHeader
        title="Custom fields"
        subtitle="Extra fields on test cases and results, such as Component, Build or Browser. They appear on the forms in the order shown here."
        actions={
          <Button onClick={() => setEditing("new")}>
            <Plus className="size-4" /> Add field
          </Button>
        }
      />
      <div
        role="tablist"
        aria-label="Field kinds"
        className="mb-4 flex gap-1 border-b border-border"
      >
        {TABS.map((t) => (
          <button
            key={t.entity}
            type="button"
            role="tab"
            aria-selected={entity === t.entity}
            onClick={() =>
              setParams(t.entity === "case" ? {} : { tab: t.entity })
            }
            className={clsx(
              "-mb-px border-b-2 px-3 py-2 text-sm font-medium",
              entity === t.entity
                ? "border-brand text-fg"
                : "border-transparent text-muted hover:text-fg",
            )}
          >
            {t.label}
          </button>
        ))}
      </div>

      {fields.length === 0 ? (
        <EmptyState
          icon={Plus}
          title={
            entity === "case"
              ? "No test case fields yet"
              : "No result fields yet"
          }
          text={
            entity === "case"
              ? "Add fields your team fills in on every test case, like Component or Automation status."
              : "Add fields testers fill in when they record a result, like Build or Browser."
          }
          action={<Button onClick={() => setEditing("new")}>Add field</Button>}
        />
      ) : (
        <ul className="divide-y divide-border rounded-lg border border-border bg-surface">
          {fields.map((f, i) => (
            <li key={f.id} className="flex items-center gap-3 px-4 py-3">
              <div className="min-w-0 flex-1">
                <p
                  className={clsx("font-medium", !f.is_active && "text-muted")}
                >
                  {f.name}
                  {f.required && (
                    <span className="ml-1 text-danger" aria-label="required">
                      *
                    </span>
                  )}
                </p>
                <p className="mt-0.5 truncate text-xs text-muted">
                  {FIELD_TYPE_LABELS[f.type]}
                  {" · "}
                  {f.project_ids === null
                    ? "All projects"
                    : f.project_ids
                        .map((id) => projectName.get(id) ?? "Deleted project")
                        .join(", ")}
                  {f.field_set_ids.length > 0 &&
                    ` · Field set: ${f.field_set_ids.map((id) => setName.get(id)).join(", ")}`}
                </p>
              </div>
              {!f.is_active && <Badge>Inactive</Badge>}
              <span className="flex gap-0.5">
                <button
                  type="button"
                  aria-label={`Move ${f.name} up`}
                  disabled={i === 0 || reorder.isPending}
                  onClick={() => move(i, -1)}
                  className="rounded p-1.5 text-muted hover:bg-surface-2 disabled:opacity-30"
                >
                  <ArrowUp className="size-4" />
                </button>
                <button
                  type="button"
                  aria-label={`Move ${f.name} down`}
                  disabled={i === fields.length - 1 || reorder.isPending}
                  onClick={() => move(i, 1)}
                  className="rounded p-1.5 text-muted hover:bg-surface-2 disabled:opacity-30"
                >
                  <ArrowDown className="size-4" />
                </button>
                <button
                  type="button"
                  aria-label={`Edit ${f.name}`}
                  onClick={() => setEditing(f)}
                  className="rounded p-1.5 text-muted hover:bg-surface-2 hover:text-fg"
                >
                  <Pencil className="size-4" />
                </button>
              </span>
            </li>
          ))}
        </ul>
      )}

      {editing && (
        <FieldEditor
          entity={entity}
          field={editing === "new" ? null : editing}
          onClose={() => setEditing(null)}
        />
      )}
    </div>
  );
}

// ------------------------------------------------------------------ editor
const TYPE_ORDER: FieldType[] = [
  "text",
  "textarea",
  "dropdown",
  "multiselect",
  "checkbox",
  "integer",
  "date",
  "url",
  "user",
  "steps",
];

function FieldEditor({
  entity,
  field,
  onClose,
}: {
  entity: FieldEntity;
  field: CustomField | null;
  onClose: () => void;
}) {
  const { data: projects = [] } = useProjects();
  const queryClient = useQueryClient();
  const toast = useToast();
  const [type, setType] = useState<FieldType>(field?.type ?? "text");
  const [name, setName] = useState(field?.name ?? "");
  const [description, setDescription] = useState(field?.description ?? "");
  const [required, setRequired] = useState(field?.required ?? false);
  const [active, setActive] = useState(field?.is_active ?? true);
  const [choices, setChoices] = useState<Choice[]>(
    field?.options.choices ?? [
      { id: "", label: "" },
      { id: "", label: "" },
    ],
  );
  const [expected, setExpected] = useState(field?.options.expected ?? true);
  const [rich, setRich] = useState(field?.options.rich ?? false);
  const [allProjects, setAllProjects] = useState(
    field ? field.project_ids === null : true,
  );
  const [projectIds, setProjectIds] = useState<string[]>(
    field?.project_ids ?? [],
  );
  const isChoice = type === "dropdown" || type === "multiselect";

  const options = () =>
    isChoice
      ? {
          choices: choices
            .filter((c) => c.label.trim())
            .map((c) =>
              c.id ? { id: c.id, label: c.label.trim() } : c.label.trim(),
            ),
        }
      : type === "steps"
        ? { expected }
        : type === "textarea"
          ? { rich }
          : {};

  const save = useMutation({
    mutationFn: () => {
      const scope = allProjects
        ? { all_projects: true }
        : { project_ids: projectIds };
      if (field)
        return api<CustomField>(`/admin/custom-fields/${field.id}`, {
          method: "PATCH",
          body: {
            name,
            description,
            required,
            is_active: active,
            options: options(),
            ...scope,
          },
        });
      return api<CustomField>("/admin/custom-fields", {
        method: "POST",
        body: {
          entity,
          type,
          name,
          description,
          required,
          options: options(),
          project_ids: allProjects ? null : projectIds,
        },
      });
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: keys.customFields });
      toast(field ? "Field saved" : "Field added");
      onClose();
    },
  });

  const remove = useMutation({
    mutationFn: () =>
      api(`/admin/custom-fields/${field!.id}`, { method: "DELETE" }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: keys.customFields });
      queryClient.invalidateQueries({ queryKey: keys.fieldSets });
      toast("Field deleted");
      onClose();
    },
  });

  return (
    <Modal
      open
      onOpenChange={(open) => !open && onClose()}
      title={
        field
          ? `Edit ${field.name}`
          : entity === "case"
            ? "Add test case field"
            : "Add result field"
      }
      footer={
        <>
          {field && (
            <Button
              variant="ghost"
              className="mr-auto text-danger"
              loading={remove.isPending}
              onClick={() => {
                if (
                  window.confirm(
                    `Delete "${field.name}"? Its values disappear from forms and lists. Old versions of test cases keep them.`,
                  )
                )
                  remove.mutate();
              }}
            >
              <Trash2 className="size-4" /> Delete
            </Button>
          )}
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button
            loading={save.isPending}
            disabled={!name.trim() || (!allProjects && projectIds.length === 0)}
            onClick={() => save.mutate()}
          >
            {field ? "Save" : "Add field"}
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <FormError
          message={
            save.error
              ? errorText(save.error)
              : remove.error
                ? errorText(remove.error)
                : null
          }
        />
        <Field label="Name" htmlFor="cf-name">
          <Input
            id="cf-name"
            autoFocus
            maxLength={120}
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        </Field>
        <Field
          label="Type"
          htmlFor="cf-type"
          hint={
            field
              ? "The type can't change once values may be stored."
              : undefined
          }
        >
          <Select
            id="cf-type"
            disabled={!!field}
            value={type}
            onChange={(e) => setType(e.target.value as FieldType)}
          >
            {TYPE_ORDER.map((t) => (
              <option key={t} value={t}>
                {FIELD_TYPE_LABELS[t]}
              </option>
            ))}
          </Select>
        </Field>

        {isChoice && (
          <fieldset className="space-y-2">
            <legend className="mb-1.5 text-sm font-medium">Choices</legend>
            {choices.map((c, i) => (
              <div key={i} className="flex items-center gap-2">
                <Input
                  aria-label={`Choice ${i + 1}`}
                  maxLength={200}
                  value={c.label}
                  onChange={(e) =>
                    setChoices(
                      choices.map((x, j) =>
                        j === i ? { ...x, label: e.target.value } : x,
                      ),
                    )
                  }
                />
                <button
                  type="button"
                  aria-label={`Remove choice ${i + 1}`}
                  disabled={choices.length === 1}
                  onClick={() => setChoices(choices.filter((_, j) => j !== i))}
                  className="rounded p-1.5 text-muted hover:bg-surface-2 hover:text-danger disabled:opacity-30"
                >
                  <Trash2 className="size-4" />
                </button>
              </div>
            ))}
            <button
              type="button"
              onClick={() => setChoices([...choices, { id: "", label: "" }])}
              className="inline-flex items-center gap-1 text-sm text-brand hover:underline"
            >
              <Plus className="size-4" /> Add choice
            </button>
            {field && (
              <p className="text-xs text-muted">
                Renaming a choice keeps the values already chosen.
              </p>
            )}
          </fieldset>
        )}
        {type === "steps" && (
          <label className="flex items-center gap-2 text-sm">
            <Checkbox
              checked={expected}
              onChange={(e) => setExpected(e.target.checked)}
            />
            Each step has an expected result
          </label>
        )}
        {type === "textarea" && (
          <label className="flex items-center gap-2 text-sm">
            <Checkbox
              checked={rich}
              onChange={(e) => setRich(e.target.checked)}
            />
            Rich text (bold, lists, links)
          </label>
        )}

        <Field
          label="Help text"
          htmlFor="cf-description"
          hint="Shown under the field on forms."
        >
          <Textarea
            id="cf-description"
            className="min-h-16"
            maxLength={1000}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
          />
        </Field>

        <label className="flex items-center gap-2 text-sm">
          <Checkbox
            checked={required}
            onChange={(e) => setRequired(e.target.checked)}
          />
          Required
          <span className="text-muted">
            {entity === "result"
              ? "(not asked for when results are added in bulk)"
              : ""}
          </span>
        </label>

        <fieldset className="space-y-2">
          <legend className="mb-1.5 text-sm font-medium">Projects</legend>
          <label className="flex items-center gap-2 text-sm">
            <input
              type="radio"
              name="cf-scope"
              checked={allProjects}
              onChange={() => setAllProjects(true)}
            />
            All projects, including new ones
          </label>
          <label className="flex items-center gap-2 text-sm">
            <input
              type="radio"
              name="cf-scope"
              checked={!allProjects}
              onChange={() => setAllProjects(false)}
            />
            Only these projects
          </label>
          {!allProjects && (
            <div className="ml-6 max-h-40 space-y-1.5 overflow-y-auto">
              {projects.map((p) => (
                <label key={p.id} className="flex items-center gap-2 text-sm">
                  <Checkbox
                    checked={projectIds.includes(p.id)}
                    onChange={(e) =>
                      setProjectIds(
                        e.target.checked
                          ? [...projectIds, p.id]
                          : projectIds.filter((id) => id !== p.id),
                      )
                    }
                  />
                  {p.name}
                </label>
              ))}
            </div>
          )}
        </fieldset>

        {field && (
          <label className="flex items-center gap-2 text-sm">
            <Checkbox
              checked={active}
              onChange={(e) => setActive(e.target.checked)}
            />
            Active
            <span className="text-muted">
              (inactive fields are hidden from forms; values are kept)
            </span>
          </label>
        )}
      </div>
    </Modal>
  );
}
