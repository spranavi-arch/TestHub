import { Plus, Trash2 } from "lucide-react";
import { useMemo } from "react";

import { useDirectory, useMembers } from "../api/hooks";
import type { CustomField, CustomValues, Step } from "../api/types";
import { Field } from "./ui/Field";
import { Checkbox, Input, Select, Textarea } from "./ui/Input";
import { RichTextEditor, RichTextView } from "./RichText";

export const FIELD_TYPE_LABELS: Record<CustomField["type"], string> = {
  checkbox: "Checkbox",
  date: "Date",
  dropdown: "Dropdown",
  integer: "Whole number",
  multiselect: "Multi-select",
  steps: "Steps",
  text: "Text (one line)",
  textarea: "Text (multi-line)",
  url: "Web address",
  user: "Person",
};

function isEmpty(value: unknown) {
  return (
    value === undefined ||
    value === null ||
    value === "" ||
    (Array.isArray(value) && value.length === 0)
  );
}

/** Drop empty values so "cleared" and "never set" look the same to the server. */
export function compactValues(values: CustomValues): CustomValues {
  return Object.fromEntries(
    Object.entries(values).filter(([, v]) => !isEmpty(v)),
  );
}

/** Required fields that are still empty (checked again by the server). */
export function missingRequired(fields: CustomField[], values: CustomValues) {
  return fields
    .filter((f) => f.required && f.type !== "checkbox" && isEmpty(values[f.id]))
    .map((f) => f.name);
}

// ------------------------------------------------------------------ one input
interface InputProps {
  field: CustomField;
  value: unknown;
  onChange: (value: unknown) => void;
  projectId: string;
  id: string;
}

export function CustomFieldInput({
  field,
  value,
  onChange,
  projectId,
  id,
}: InputProps) {
  const choices = field.options.choices ?? [];
  switch (field.type) {
    case "checkbox":
      return (
        <label className="flex items-center gap-2 text-sm">
          <Checkbox
            id={id}
            checked={value === true}
            onChange={(e) => onChange(e.target.checked)}
          />
          Yes
        </label>
      );
    case "date":
      return (
        <Input
          id={id}
          type="date"
          className="max-w-48"
          value={(value as string) ?? ""}
          onChange={(e) => onChange(e.target.value || null)}
        />
      );
    case "integer":
      return (
        <Input
          id={id}
          type="number"
          step={1}
          inputMode="numeric"
          className="max-w-48"
          value={value === null || value === undefined ? "" : String(value)}
          onChange={(e) =>
            onChange(e.target.value === "" ? null : Number(e.target.value))
          }
        />
      );
    case "dropdown":
      return (
        <Select
          id={id}
          value={(value as string) ?? ""}
          onChange={(e) => onChange(e.target.value || null)}
        >
          <option value="">Not set</option>
          {choices.map((c) => (
            <option key={c.id} value={c.id}>
              {c.label}
            </option>
          ))}
        </Select>
      );
    case "multiselect": {
      const selected = new Set((value as string[] | undefined) ?? []);
      return (
        <div
          id={id}
          role="group"
          aria-label={field.name}
          className="flex flex-wrap gap-x-4 gap-y-1.5 rounded-md border border-border px-3 py-2"
        >
          {choices.map((c) => (
            <label key={c.id} className="flex items-center gap-1.5 text-sm">
              <Checkbox
                checked={selected.has(c.id)}
                onChange={(e) => {
                  const next = new Set(selected);
                  if (e.target.checked) next.add(c.id);
                  else next.delete(c.id);
                  // Keep the admin's choice order, not click order.
                  onChange(
                    choices.filter((x) => next.has(x.id)).map((x) => x.id),
                  );
                }}
              />
              {c.label}
            </label>
          ))}
        </div>
      );
    }
    case "textarea":
      return field.options.rich ? (
        <RichTextEditor
          compact
          label={field.name}
          projectId={projectId}
          allowImages={false}
          value={(value as string) ?? ""}
          onChange={(html) => onChange(html)}
        />
      ) : (
        <Textarea
          id={id}
          value={(value as string) ?? ""}
          onChange={(e) => onChange(e.target.value)}
        />
      );
    case "url":
      return (
        <Input
          id={id}
          type="url"
          placeholder="https://"
          value={(value as string) ?? ""}
          onChange={(e) => onChange(e.target.value)}
        />
      );
    case "user":
      return (
        <PersonSelect
          id={id}
          projectId={projectId}
          value={(value as string) ?? ""}
          onChange={onChange}
        />
      );
    case "steps":
      return (
        <StepsInput
          field={field}
          projectId={projectId}
          value={(value as Step[] | undefined) ?? []}
          onChange={onChange}
        />
      );
    default:
      return (
        <Input
          id={id}
          maxLength={1000}
          value={(value as string) ?? ""}
          onChange={(e) => onChange(e.target.value)}
        />
      );
  }
}

function PersonSelect({
  id,
  projectId,
  value,
  onChange,
}: {
  id: string;
  projectId: string;
  value: string;
  onChange: (value: unknown) => void;
}) {
  const { data: members = [] } = useMembers(projectId);
  const people = members.filter((m) => m.is_active);
  return (
    <Select
      id={id}
      value={value}
      onChange={(e) => onChange(e.target.value || null)}
    >
      <option value="">Nobody</option>
      {people.map((m) => (
        <option key={m.user_id} value={m.user_id}>
          {m.name}
        </option>
      ))}
    </Select>
  );
}

function StepsInput({
  field,
  projectId,
  value,
  onChange,
}: {
  field: CustomField;
  projectId: string;
  value: Step[];
  onChange: (value: unknown) => void;
}) {
  const withExpected = field.options.expected !== false;
  const rows = value.length ? value : [{ instruction: "", expected: "" }];
  const update = (i: number, patch: Partial<Step>) =>
    onChange(rows.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  return (
    <div className="space-y-2">
      {rows.map((step, i) => (
        <div key={i} className="flex items-start gap-2">
          <span className="mt-2 w-5 shrink-0 text-right text-xs text-muted">
            {i + 1}
          </span>
          <div
            className={
              withExpected ? "grid flex-1 gap-2 sm:grid-cols-2" : "flex-1"
            }
          >
            <RichTextEditor
              compact
              label={`${field.name} step ${i + 1}`}
              projectId={projectId}
              allowImages={false}
              placeholder="Step"
              value={step.instruction}
              onChange={(html) => update(i, { instruction: html })}
            />
            {withExpected && (
              <RichTextEditor
                compact
                label={`${field.name} step ${i + 1} expected result`}
                projectId={projectId}
                allowImages={false}
                placeholder="Expected result"
                value={step.expected ?? ""}
                onChange={(html) => update(i, { expected: html })}
              />
            )}
          </div>
          <button
            type="button"
            aria-label={`Remove ${field.name} step ${i + 1}`}
            onClick={() => onChange(rows.filter((_, j) => j !== i))}
            className="mt-1 rounded p-1.5 text-muted hover:bg-surface-2 hover:text-danger"
          >
            <Trash2 className="size-4" />
          </button>
        </div>
      ))}
      <button
        type="button"
        onClick={() => onChange([...rows, { instruction: "", expected: "" }])}
        className="ml-7 inline-flex items-center gap-1 text-sm text-brand hover:underline"
      >
        <Plus className="size-4" /> Add step
      </button>
    </div>
  );
}

// ------------------------------------------------------------------ a group of inputs
export function CustomFieldsForm({
  fields,
  values,
  onChange,
  projectId,
  idPrefix = "cf",
  requiredHint = true,
}: {
  fields: CustomField[];
  values: CustomValues;
  onChange: (values: CustomValues) => void;
  projectId: string;
  idPrefix?: string;
  requiredHint?: boolean;
}) {
  if (!fields.length) return null;
  return (
    <div className="space-y-4">
      {fields.map((f) => {
        const id = `${idPrefix}-${f.id}`;
        return (
          <Field
            key={f.id}
            label={f.required && requiredHint ? `${f.name} *` : f.name}
            htmlFor={id}
            hint={f.description || undefined}
          >
            <CustomFieldInput
              id={id}
              field={f}
              projectId={projectId}
              value={values[f.id]}
              onChange={(v) => onChange({ ...values, [f.id]: v })}
            />
          </Field>
        );
      })}
    </div>
  );
}

// ------------------------------------------------------------------ read-only display
export function useFieldValueText() {
  const { data: people = [] } = useDirectory();
  const names = useMemo(
    () => new Map(people.map((p) => [p.id, p.name])),
    [people],
  );
  return (field: CustomField, value: unknown): string => {
    if (isEmpty(value)) return "";
    const labels = new Map(
      (field.options.choices ?? []).map((c) => [c.id, c.label]),
    );
    switch (field.type) {
      case "checkbox":
        return value ? "Yes" : "No";
      case "dropdown":
        return labels.get(value as string) ?? "";
      case "multiselect":
        return (value as string[])
          .map((v) => labels.get(v))
          .filter(Boolean)
          .join(", ");
      case "user":
        return names.get(value as string) ?? "Former member";
      case "date":
        return new Date(`${value as string}T00:00:00`).toLocaleDateString(
          undefined,
          {
            day: "numeric",
            month: "short",
            year: "numeric",
          },
        );
      default:
        return String(value);
    }
  };
}

/** Values as a definition list. Fields without a value are left out unless `showEmpty`. */
export function CustomFieldsView({
  fields,
  values,
  showEmpty = false,
}: {
  fields: CustomField[];
  values: CustomValues;
  showEmpty?: boolean;
}) {
  const text = useFieldValueText();
  const shown = fields.filter((f) => showEmpty || !isEmpty(values[f.id]));
  if (!shown.length) return null;
  return (
    <dl className="grid grid-cols-[minmax(7rem,auto)_1fr] gap-x-4 gap-y-2 text-sm">
      {shown.map((f) => {
        const value = values[f.id];
        return (
          <div key={f.id} className="contents">
            <dt className="text-muted">{f.name}</dt>
            <dd className="min-w-0 break-words">
              {isEmpty(value) ? (
                <span className="text-muted">Not set</span>
              ) : f.type === "url" ? (
                <a
                  href={value as string}
                  target="_blank"
                  rel="noreferrer noopener"
                  className="text-brand hover:underline"
                >
                  {value as string}
                </a>
              ) : f.type === "textarea" && f.options.rich ? (
                <RichTextView html={value as string} />
              ) : f.type === "textarea" ? (
                <span className="whitespace-pre-wrap">{value as string}</span>
              ) : f.type === "steps" ? (
                <ol className="list-decimal space-y-1 pl-5">
                  {(value as Step[]).map((s, i) => (
                    <li key={i}>
                      <RichTextView html={s.instruction} />
                      {s.expected ? (
                        <div className="text-muted">
                          <RichTextView html={s.expected} />
                        </div>
                      ) : null}
                    </li>
                  ))}
                </ol>
              ) : (
                text(f, value)
              )}
            </dd>
          </div>
        );
      })}
    </dl>
  );
}
