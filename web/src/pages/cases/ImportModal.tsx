import { useMutation, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, FileSpreadsheet, Save, Upload } from "lucide-react";
import { useEffect, useState } from "react";

import { api, ApiError, apiForm, errorText } from "../../api/client";
import { keys, useImportMappings, useJob } from "../../api/hooks";
import type {
  FieldType,
  ImportField,
  ImportMapping,
  ImportPreview,
  ImportResult,
} from "../../api/types";
import { Button } from "../../components/ui/Button";
import { FormError } from "../../components/ui/Field";
import { Input, Select } from "../../components/ui/Input";
import { Modal } from "../../components/ui/Modal";
import { useToast } from "../../components/ui/Toast";

interface MapField {
  key: string; // ImportField, or "cf:<field id>"
  label: string;
  hint: string;
}

const FIELDS: { field: ImportField; label: string; hint: string }[] = [
  {
    field: "title",
    label: "Title",
    hint: "Required. A row with an empty title adds a step to the case above.",
  },
  {
    field: "suite",
    label: "Suite",
    hint: 'Created if missing. Blank cells repeat the row above; none at all = "Imported".',
  },
  {
    field: "section",
    label: "Section",
    hint: 'Created if missing. Defaults to "General".',
  },
  {
    field: "steps",
    label: "Steps",
    hint: 'One step per row, or numbered lines ("1. ...") in one cell.',
  },
  {
    field: "expected",
    label: "Expected result",
    hint: "Matched to the steps in the same way.",
  },
  { field: "preconditions", label: "Preconditions", hint: "" },
  {
    field: "priority",
    label: "Priority",
    hint: "Critical, High, Medium, Low (P0–P3 works too).",
  },
  {
    field: "type",
    label: "Type",
    hint: "Must match one of your test case types.",
  },
  { field: "estimate", label: "Estimate", hint: "Minutes, or e.g. 1h 30m." },
  {
    field: "external_id",
    label: "External ID",
    hint: "Unique in the project, e.g. a requirement or ticket ID.",
  },
  {
    field: "automation_id",
    label: "Automation ID",
    hint: "Unique in the project, e.g. a Playwright test title.",
  },
  {
    field: "references",
    label: "References",
    hint: "Requirement keys or ticket IDs, separated by commas.",
  },
  { field: "automated", label: "Automated", hint: "Yes or No." },
  {
    field: "user_story",
    label: "User story",
    hint: "A ticket ID or link, e.g. JIRA-123.",
  },
];

const CUSTOM_HINTS: Partial<Record<FieldType, string>> = {
  checkbox: "Yes/No, True/False or 1/0.",
  date: "YYYY-MM-DD, or e.g. 31/12/2026.",
  dropdown: "One of the field's choices (any capitalisation).",
  multiselect: "Choices separated by commas or semicolons.",
  integer: "A whole number.",
  steps: 'Numbered lines ("1. ...") in one cell.',
  user: "The person's email address (or full name).",
  url: "A web address starting with http:// or https://.",
};

interface RowError {
  row: number;
  message: string;
}

export function ImportModal({
  projectId,
  onClose,
}: {
  projectId: string;
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<ImportPreview | null>(null);
  const [mapping, setMapping] = useState<Record<string, number>>({});
  const [result, setResult] = useState<ImportResult | null>(null);
  const [rowErrors, setRowErrors] = useState<RowError[]>([]);
  const [jobError, setJobError] = useState<string | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const [mappingName, setMappingName] = useState("");
  const { data: saved = [] } = useImportMappings(projectId, !!preview);
  const job = useJob(jobId);

  function finished(r: ImportResult) {
    setResult(r);
    queryClient.invalidateQueries({ queryKey: keys.cases(projectId) });
    queryClient.invalidateQueries({ queryKey: keys.suites(projectId) });
    queryClient.invalidateQueries({ queryKey: keys.activity(projectId) });
  }

  // A background import reports back through its job.
  useEffect(() => {
    const j = job.data;
    if (!j || !jobId) return;
    if (j.status === "done") {
      setJobId(null);
      finished(j.result as unknown as ImportResult);
    } else if (j.status === "failed") {
      setJobId(null);
      setJobError(j.error ?? "The import failed.");
      setRowErrors((j.result as { errors?: RowError[] } | null)?.errors ?? []);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [job.data, jobId]);

  const load = useMutation({
    mutationFn: (f: File) => {
      const form = new FormData();
      form.append("file", f);
      return apiForm<ImportPreview>(
        `/projects/${projectId}/cases/import/preview`,
        form,
      );
    },
    onSuccess: (p) => {
      setPreview(p);
      setMapping(p.mapping);
    },
  });

  const run = useMutation({
    mutationFn: () => {
      const form = new FormData();
      form.append("file", file!);
      form.append("mapping", JSON.stringify(mapping));
      return apiForm<ImportResult | { job_id: string }>(
        `/projects/${projectId}/cases/import`,
        form,
      );
    },
    onMutate: () => {
      setRowErrors([]);
      setJobError(null);
    },
    onSuccess: (r) => {
      if ("job_id" in r) setJobId(r.job_id);
      else finished(r);
    },
    onError: (e) => {
      const errors =
        e instanceof ApiError
          ? (e.detail as { errors?: RowError[] } | null)?.errors
          : undefined;
      setRowErrors(errors ?? []);
    },
  });

  const saveMapping = useMutation({
    mutationFn: () => {
      // Saved by column header so it fits the next file with the same headers.
      const byHeader: Record<string, string> = {};
      for (const [key, index] of Object.entries(mapping))
        if (preview!.headers[index]) byHeader[key] = preview!.headers[index];
      return api<ImportMapping>(`/projects/${projectId}/import-mappings`, {
        method: "POST",
        body: { name: mappingName.trim(), mapping: byHeader },
      });
    },
    onSuccess: (m) => {
      queryClient.invalidateQueries({
        queryKey: keys.importMappings(projectId),
      });
      toast(`Mapping "${m.name}" saved`);
      setMappingName("");
    },
    onError: (e) => toast(errorText(e), "error"),
  });

  function applySaved(id: string) {
    const m = saved.find((x) => x.id === id);
    if (!m || !preview) return;
    const index = new Map(
      preview.headers.map((h, i) => [h.trim().toLowerCase(), i]),
    );
    const next: Record<string, number> = {};
    let missing = 0;
    for (const [key, header] of Object.entries(m.mapping)) {
      const i = index.get(header.trim().toLowerCase());
      if (i === undefined) missing += 1;
      else next[key] = i;
    }
    setMapping(next);
    if (missing)
      toast(
        `${missing} column${missing === 1 ? " isn't" : "s aren't"} in this file, so ${missing === 1 ? "it was" : "they were"} left out.`,
        "error",
      );
  }

  const importing = run.isPending || !!jobId;
  const step = result ? 3 : preview ? 2 : 1;
  const customFields: MapField[] = (preview?.custom_fields ?? []).map((f) => ({
    key: f.key,
    label: f.required ? `${f.name} *` : f.name,
    hint: [CUSTOM_HINTS[f.type], f.required ? "Required on every case." : ""]
      .filter(Boolean)
      .join(" "),
  }));
  const allFields: MapField[] = [
    ...FIELDS.map((f) => ({ key: f.field, label: f.label, hint: f.hint })),
    ...customFields,
  ];
  const mappedColumns = allFields.filter((f) => mapping[f.key] !== undefined);
  const errorMessage = jobError ?? (run.error ? errorText(run.error) : null);

  const footer =
    step === 1 ? (
      <Button variant="secondary" onClick={onClose}>
        Cancel
      </Button>
    ) : step === 2 ? (
      <>
        <Button
          variant="secondary"
          disabled={importing}
          onClick={() => {
            setPreview(null);
            setFile(null);
            setRowErrors([]);
            setJobError(null);
            run.reset();
          }}
        >
          Choose another file
        </Button>
        <Button
          loading={importing}
          disabled={mapping.title === undefined}
          onClick={() => run.mutate()}
        >
          Import {preview!.row_count.toLocaleString()} row
          {preview!.row_count === 1 ? "" : "s"}
        </Button>
      </>
    ) : (
      <Button onClick={onClose}>Done</Button>
    );

  const mappingSelect = (f: MapField) => (
    <div key={f.key}>
      <label htmlFor={`map-${f.key}`} className="text-sm font-medium">
        {f.label}
      </label>
      <Select
        id={`map-${f.key}`}
        className="mt-1"
        value={mapping[f.key] ?? ""}
        onChange={(e) =>
          setMapping((m) => {
            const next = { ...m };
            if (e.target.value === "") delete next[f.key];
            else next[f.key] = Number(e.target.value);
            return next;
          })
        }
      >
        <option value="">
          {f.key === "title" ? "Choose a column…" : "Not imported"}
        </option>
        {preview!.headers.map((h, i) => (
          <option key={i} value={i}>
            {h || `Column ${i + 1}`}
          </option>
        ))}
      </Select>
      {f.hint && <p className="mt-1 text-xs text-muted">{f.hint}</p>}
    </div>
  );

  return (
    <Modal
      open
      wide
      onOpenChange={(o) => !o && onClose()}
      title="Import test cases from CSV"
      description={`Step ${step} of 3: ${["Choose a file", "Match the columns", "Done"][step - 1]}`}
      footer={footer}
    >
      {step === 1 && (
        <div className="space-y-4">
          <FormError message={load.error ? errorText(load.error) : null} />
          <label className="flex cursor-pointer flex-col items-center gap-2 rounded-lg border-2 border-dashed border-border px-6 py-10 text-center hover:border-brand">
            {load.isPending ? (
              <Upload className="size-8 animate-pulse text-brand" />
            ) : (
              <FileSpreadsheet className="size-8 text-muted" />
            )}
            <span className="text-sm font-medium">
              {load.isPending ? "Reading the file…" : "Choose a CSV file"}
            </span>
            <span className="text-xs text-muted">
              In Excel or Google Sheets: File › Download or Save as › CSV. Up to
              25 MB and 50,000 rows.
            </span>
            <input
              type="file"
              accept=".csv,text/csv"
              className="sr-only"
              aria-label="CSV file"
              onChange={(e) => {
                const f = e.target.files?.[0];
                if (f) {
                  setFile(f);
                  load.mutate(f);
                }
                e.target.value = "";
              }}
            />
          </label>
          <p className="text-xs text-muted">
            Nothing is saved until you confirm in the next step. If any row has
            a problem, nothing is imported and every problem is listed by row
            number.
          </p>
        </div>
      )}

      {step === 2 && preview && (
        <div className="space-y-5">
          <p className="text-sm">
            <span className="font-medium">{file?.name}</span> ·{" "}
            {preview.row_count.toLocaleString()} rows · separated by{" "}
            {preview.delimiter === "\t" ? "tabs" : `"${preview.delimiter}"`}
          </p>
          {preview.background && (
            <p className="rounded-md border border-border bg-surface-2 px-3 py-2 text-sm">
              This is a large file, so it imports in the background. You can
              keep this window open to follow it; closing it doesn't stop the
              import.
            </p>
          )}
          {jobId && (
            <div aria-live="polite">
              <p className="mb-1 text-sm">
                {job.data?.status === "running"
                  ? `Importing… ${job.data.progress}%`
                  : "Waiting to start…"}
              </p>
              <div
                role="progressbar"
                aria-label="Import progress"
                aria-valuenow={job.data?.progress ?? 0}
                aria-valuemin={0}
                aria-valuemax={100}
                className="h-2 overflow-hidden rounded-full bg-surface-2"
              >
                <div
                  className="h-full rounded-full bg-brand transition-[width]"
                  style={{ width: `${job.data?.progress ?? 0}%` }}
                />
              </div>
            </div>
          )}
          {errorMessage && (
            <div className="rounded-md border border-danger/40 bg-danger-soft p-3 text-sm">
              <p className="font-medium text-danger">{errorMessage}</p>
              {rowErrors.length > 0 && (
                <ul className="mt-2 max-h-40 space-y-0.5 overflow-y-auto">
                  {rowErrors.map((e, i) => (
                    <li key={i}>
                      <span className="font-medium">Row {e.row}:</span>{" "}
                      {e.message}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}

          <div className="flex flex-wrap items-end gap-3 rounded-md border border-border px-3 py-2.5">
            {saved.length > 0 && (
              <label className="text-sm">
                <span className="mb-1 block font-medium">
                  Use a saved mapping
                </span>
                <Select
                  className="w-56"
                  value=""
                  onChange={(e) => applySaved(e.target.value)}
                >
                  <option value="">Choose…</option>
                  {saved.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.name}
                    </option>
                  ))}
                </Select>
              </label>
            )}
            <form
              className="ml-auto flex items-end gap-2"
              onSubmit={(e) => {
                e.preventDefault();
                saveMapping.mutate();
              }}
            >
              <label className="text-sm">
                <span className="mb-1 block font-medium">
                  Save this mapping as
                </span>
                <Input
                  className="w-48"
                  maxLength={120}
                  placeholder="e.g. Regression sheet"
                  value={mappingName}
                  onChange={(e) => setMappingName(e.target.value)}
                />
              </label>
              <Button
                type="submit"
                variant="secondary"
                loading={saveMapping.isPending}
                disabled={!mappingName.trim() || !Object.keys(mapping).length}
              >
                <Save className="size-4" /> Save
              </Button>
            </form>
          </div>

          <div className="grid gap-x-6 gap-y-3 sm:grid-cols-2">
            {FIELDS.map((f) =>
              mappingSelect({ key: f.field, label: f.label, hint: f.hint }),
            )}
          </div>
          {customFields.length > 0 && (
            <div>
              <h3 className="mb-2 border-b border-border pb-1 text-sm font-semibold">
                Custom fields
              </h3>
              <div className="grid gap-x-6 gap-y-3 sm:grid-cols-2">
                {customFields.map(mappingSelect)}
              </div>
            </div>
          )}
          <div>
            <p className="mb-1.5 text-sm font-medium">
              Preview (first {Math.min(preview.rows.length, 8)} rows)
            </p>
            <div className="overflow-x-auto rounded-md border border-border">
              <table className="w-full text-xs">
                <thead className="bg-surface-2 text-left text-muted">
                  <tr>
                    <th className="px-2 py-1.5 font-medium">Row</th>
                    {mappedColumns.map((f) => (
                      <th
                        key={f.key}
                        className="px-2 py-1.5 font-medium whitespace-nowrap"
                      >
                        {f.label}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {preview.rows.slice(0, 8).map((row, r) => (
                    <tr key={r} className="border-t border-border align-top">
                      <td className="px-2 py-1.5 text-muted">{r + 2}</td>
                      {mappedColumns.map((f) => (
                        <td
                          key={f.key}
                          className="max-w-56 px-2 py-1.5 whitespace-pre-line"
                        >
                          {(row[mapping[f.key]] ?? "").slice(0, 160)}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {step === 3 && result && (
        <div className="flex items-start gap-3">
          <CheckCircle2 className="mt-0.5 size-6 shrink-0 text-brand" />
          <div className="text-sm">
            <p className="font-medium">
              Imported {result.cases.toLocaleString()} test case
              {result.cases === 1 ? "" : "s"}.
            </p>
            <p className="mt-1 text-muted">
              {result.suites
                ? `${result.suites} new suite${result.suites === 1 ? "" : "s"}`
                : "No new suites"}{" "}
              and{" "}
              {result.sections
                ? `${result.sections} new section${result.sections === 1 ? "" : "s"}`
                : "no new sections"}{" "}
              were created. Each case starts at version 1.
            </p>
          </div>
        </div>
      )}
    </Modal>
  );
}
