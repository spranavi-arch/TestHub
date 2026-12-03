import { useMutation, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, FileSpreadsheet, Upload } from "lucide-react";
import { useState } from "react";

import { ApiError, apiForm, errorText } from "../../api/client";
import { keys } from "../../api/hooks";
import type { ImportField, ImportPreview, ImportResult } from "../../api/types";
import { Button } from "../../components/ui/Button";
import { FormError } from "../../components/ui/Field";
import { Select } from "../../components/ui/Input";
import { Modal } from "../../components/ui/Modal";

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
];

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
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<ImportPreview | null>(null);
  const [mapping, setMapping] = useState<Partial<Record<ImportField, number>>>(
    {},
  );
  const [result, setResult] = useState<ImportResult | null>(null);
  const [rowErrors, setRowErrors] = useState<RowError[]>([]);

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
      return apiForm<ImportResult>(`/projects/${projectId}/cases/import`, form);
    },
    onMutate: () => setRowErrors([]),
    onSuccess: (r) => {
      setResult(r);
      queryClient.invalidateQueries({ queryKey: keys.cases(projectId) });
      queryClient.invalidateQueries({ queryKey: keys.suites(projectId) });
      queryClient.invalidateQueries({ queryKey: keys.activity(projectId) });
    },
    onError: (e) => {
      const errors =
        e instanceof ApiError
          ? (e.detail as { errors?: RowError[] } | null)?.errors
          : undefined;
      setRowErrors(errors ?? []);
    },
  });

  const step = result ? 3 : preview ? 2 : 1;
  const mappedColumns = FIELDS.filter((f) => mapping[f.field] !== undefined);

  const footer =
    step === 1 ? (
      <Button variant="secondary" onClick={onClose}>
        Cancel
      </Button>
    ) : step === 2 ? (
      <>
        <Button
          variant="secondary"
          onClick={() => {
            setPreview(null);
            setFile(null);
            setRowErrors([]);
            run.reset();
          }}
        >
          Choose another file
        </Button>
        <Button
          loading={run.isPending}
          disabled={mapping.title === undefined}
          onClick={() => run.mutate()}
        >
          Import {preview!.row_count} row{preview!.row_count === 1 ? "" : "s"}
        </Button>
      </>
    ) : (
      <Button onClick={onClose}>Done</Button>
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
              5 MB and 5,000 rows.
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
            {preview.row_count} rows · separated by{" "}
            {preview.delimiter === "\t" ? "tabs" : `"${preview.delimiter}"`}
          </p>
          {run.error && (
            <div className="rounded-md border border-danger/40 bg-danger-soft p-3 text-sm">
              <p className="font-medium text-danger">{errorText(run.error)}</p>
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
          <div className="grid gap-x-6 gap-y-3 sm:grid-cols-2">
            {FIELDS.map(({ field, label, hint }) => (
              <div key={field}>
                <label htmlFor={`map-${field}`} className="text-sm font-medium">
                  {label}
                </label>
                <Select
                  id={`map-${field}`}
                  className="mt-1"
                  value={mapping[field] ?? ""}
                  onChange={(e) =>
                    setMapping((m) => {
                      const next = { ...m };
                      if (e.target.value === "") delete next[field];
                      else next[field] = Number(e.target.value);
                      return next;
                    })
                  }
                >
                  <option value="">
                    {field === "title" ? "Choose a column…" : "Not imported"}
                  </option>
                  {preview.headers.map((h, i) => (
                    <option key={i} value={i}>
                      {h || `Column ${i + 1}`}
                    </option>
                  ))}
                </Select>
                {hint && <p className="mt-1 text-xs text-muted">{hint}</p>}
              </div>
            ))}
          </div>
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
                        key={f.field}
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
                          key={f.field}
                          className="max-w-56 px-2 py-1.5 whitespace-pre-line"
                        >
                          {(row[mapping[f.field]!] ?? "").slice(0, 160)}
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
              Imported {result.cases} test case{result.cases === 1 ? "" : "s"}.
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
