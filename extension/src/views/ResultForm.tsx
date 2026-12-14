import clsx from "clsx";
import { Camera, Paperclip, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";

import type { Session } from "../App";
import { api, ApiError, textToHtml, type Mentioned } from "../lib/api";
import { captureScreen, screenshotName, toShot, type Shot } from "../lib/shots";
import type { CustomField, Project, RunCase, RunCaseDetail } from "../lib/types";
import { attachToResult, MAX_BYTES, MAX_FILES } from "../lib/upload";
import { Button, ErrorBox, inputClass, useLoad } from "../ui";
import { MentionBox } from "./MentionBox";

// Required result fields the extension can fill in itself; others need the web app.
const SIMPLE: CustomField["type"][] = ["text", "textarea", "url", "integer", "dropdown", "checkbox", "date"];

/** One case's result, as on the web case panel: status, comment (with @mentions), required fields,
 * time taken and screenshots (pasted or attached). Nothing is lost on a failed save. */
export function ResultForm({
  session,
  project,
  runCase,
  webLink,
  onSaved,
}: {
  session: Session;
  project: Project;
  runCase: RunCase;
  webLink: string;
  onSaved: () => void;
}) {
  const [statusId, setStatusId] = useState<string | null>(null);
  const [comment, setComment] = useState("");
  const [mentioned, setMentioned] = useState<Mentioned[]>([]);
  const [minutes, setMinutes] = useState("");
  const [shots, setShots] = useState<Shot[]>([]);
  const [values, setValues] = useState<Record<string, unknown>>({});
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [failedUploads, setFailedUploads] = useState<{ resultId: string; shot: Shot }[]>([]);
  const fileInput = useRef<HTMLInputElement>(null);
  const [capturing, setCapturing] = useState(false);

  const recordable = session.statuses.filter((s) => s.system_key !== "untested");
  const fields = useLoad(() => api<CustomField[]>("/custom-fields"), []);
  const required = useMemo(
    () =>
      (fields.data ?? [])
        .filter(
          (f) => f.entity === "result" && f.is_active && f.required && (f.project_ids === null || f.project_ids.includes(project.id)),
        )
        .sort((a, b) => a.position - b.position),
    [fields.data, project.id],
  );
  const shown = required.filter((f) => SIMPLE.includes(f.type));
  const unsupported = required.filter((f) => !SIMPLE.includes(f.type));

  // Paste an image (Ctrl+V) anywhere in the panel.
  useEffect(() => {
    const onPaste = (e: ClipboardEvent) => {
      const images = [...(e.clipboardData?.files ?? [])].filter((f) => f.type.startsWith("image/"));
      if (images.length) addFiles(images);
    };
    window.addEventListener("paste", onPaste);
    return () => window.removeEventListener("paste", onPaste);
  });

  function addFiles(files: File[]) {
    setError(null);
    for (const file of files) {
      if (file.size > MAX_BYTES) setError(`${file.name} is larger than 25 MB.`);
      else {
        const shot = toShot(file, file.name || `pasted-${runCase.key}.png`);
        setShots((current) => (current.length >= MAX_FILES ? current : [...current, shot]));
      }
    }
  }

  async function takeScreenshot() {
    setError(null);
    setCapturing(true);
    try {
      const blob = await captureScreen();
      if (blob) addFiles([new File([blob], screenshotName(), { type: "image/png" })]);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setCapturing(false);
    }
  }

  async function uploadAll(pairs: { resultId: string; shot: Shot }[]) {
    const failed: typeof pairs = [];
    for (const [i, pair] of pairs.entries()) {
      setBusy(`Uploading screenshots… ${i + 1}/${pairs.length}`);
      try {
        await attachToResult(pair.resultId, pair.shot.file);
      } catch (e) {
        session.handle(e);
        failed.push(pair);
      }
    }
    return failed;
  }

  async function save() {
    if (!statusId) return;
    setError(null);
    setBusy("Saving…");
    try {
      const people = mentioned.filter((m) => comment.includes(`@${m.name}`));
      const detail = await api<RunCaseDetail>(`/run-cases/${runCase.id}/results`, {
        method: "POST",
        body: {
          status_id: statusId,
          comment: textToHtml(comment, people),
          time_spent_min: minutes ? Number(minutes) : null,
          custom_values: values,
        },
      });
      const failed = await uploadAll(shots.map((shot) => ({ resultId: detail.results[0].id, shot })));
      if (failed.length) {
        // The result is saved; only some screenshots are missing. Offer to retry just those.
        setFailedUploads(failed);
        setError(`The result was saved, but ${failed.length} screenshot upload(s) failed.`);
        return;
      }
      reset();
      onSaved();
    } catch (e) {
      setError(e instanceof ApiError && e.status === 422 ? `${e.message}. Fill it in, or open the case in TestHub.` : session.handle(e));
    } finally {
      setBusy(null);
    }
  }

  async function retryUploads() {
    setError(null);
    const failed = await uploadAll(failedUploads);
    setBusy(null);
    setFailedUploads(failed);
    if (failed.length) setError(`${failed.length} screenshot upload(s) still failed.`);
    else {
      reset();
      onSaved();
    }
  }

  function reset() {
    for (const s of shots) URL.revokeObjectURL(s.url);
    setShots([]);
    setComment("");
    setMentioned([]);
    setMinutes("");
    setValues({});
    setStatusId(null);
    setFailedUploads([]);
  }

  return (
    <section aria-label="Add result" className="space-y-2 rounded-md border border-border bg-surface p-2.5">
      <h3 className="text-sm font-semibold">Add result</h3>
      <div className="flex flex-wrap gap-1" role="radiogroup" aria-label="Status">
        {recordable.map((s) => (
          <button
            key={s.id}
            type="button"
            role="radio"
            aria-checked={statusId === s.id}
            onClick={() => setStatusId(s.id)}
            className={clsx(
              "rounded-md border px-2 py-1 text-xs font-medium",
              statusId === s.id ? "text-white" : "border-border bg-surface hover:bg-surface-2",
            )}
            style={statusId === s.id ? { background: s.color, borderColor: s.color } : undefined}
          >
            {s.name}
          </button>
        ))}
      </div>

      <MentionBox
        projectId={project.id}
        value={comment}
        onChange={setComment}
        onPick={(p) => setMentioned((cur) => (cur.some((m) => m.id === p.id) ? cur : [...cur, p]))}
      />

      {shown.map((f) => (
        <FieldInput key={f.id} field={f} value={values[f.id]} onChange={(v) => setValues((cur) => ({ ...cur, [f.id]: v }))} />
      ))}
      {unsupported.length > 0 && (
        <p className="text-xs text-muted">
          This run also needs {unsupported.map((f) => f.name).join(", ")}.{" "}
          <a href={webLink} target="_blank" rel="noreferrer" className="text-brand underline">
            Open in TestHub
          </a>{" "}
          to record this case.
        </p>
      )}

      <div className="flex flex-wrap items-center gap-1.5">
        <Button variant="secondary" size="sm" onClick={() => fileInput.current?.click()} title="Attach screenshots or other files">
          <Paperclip className="size-3.5" /> Attach
        </Button>
        <Button
          variant="secondary"
          size="sm"
          loading={capturing}
          disabled={capturing || shots.length >= MAX_FILES}
          onClick={takeScreenshot}
          title="Take a screenshot of a tab, window or your screen (Chrome asks which)"
        >
          {!capturing && <Camera className="size-3.5" />} Screenshot
        </Button>
        <span className="whitespace-nowrap text-xs text-muted">or paste</span>
        <input
          ref={fileInput}
          type="file"
          multiple
          hidden
          onChange={(e) => {
            addFiles([...(e.target.files ?? [])]);
            e.target.value = "";
          }}
        />
        <input
          className={inputClass + " ml-auto w-32 min-w-0"}
          type="number"
          min={0}
          placeholder="Time taken (min)"
          aria-label="Time taken (minutes)"
          title="Time taken (minutes)"
          value={minutes}
          onChange={(e) => setMinutes(e.target.value)}
        />
      </div>

      {shots.length > 0 && (
        <ul className="flex flex-wrap gap-1.5" aria-label="Screenshots">
          {shots.map((s) => (
            <li key={s.id} className="relative">
              <a href={s.url} target="_blank" rel="noreferrer" title={s.file.name}>
                <img src={s.url} alt={s.file.name} className="h-14 w-20 rounded border border-border object-cover" />
              </a>
              <button
                type="button"
                aria-label={`Remove ${s.file.name}`}
                className="absolute -top-1.5 -right-1.5 rounded-full bg-fg p-0.5 text-bg"
                onClick={() => {
                  URL.revokeObjectURL(s.url);
                  setShots((cur) => cur.filter((x) => x.id !== s.id));
                }}
              >
                <X className="size-3" />
              </button>
            </li>
          ))}
          <li className="self-end text-xs text-muted">
            {shots.length}/{MAX_FILES}
          </li>
        </ul>
      )}

      {error && (
        <ErrorBox
          message={error}
          action={
            failedUploads.length > 0 ? (
              <Button size="sm" variant="secondary" onClick={() => void retryUploads()}>
                Retry uploads
              </Button>
            ) : undefined
          }
        />
      )}

      <Button
        className="w-full"
        disabled={!statusId || failedUploads.length > 0 || unsupported.length > 0}
        loading={!!busy}
        onClick={() => void save()}
      >
        {busy ?? `Save result${shots.length ? ` with ${shots.length} file${shots.length > 1 ? "s" : ""}` : ""}`}
      </Button>
    </section>
  );
}

function FieldInput({ field, value, onChange }: { field: CustomField; value: unknown; onChange: (v: unknown) => void }) {
  const id = `field-${field.id}`;
  const label = (
    <label htmlFor={id} className="mb-0.5 block text-xs font-medium">
      {field.name} <span className="text-danger">*</span>
    </label>
  );
  if (field.type === "checkbox") {
    return (
      <label className="flex items-center gap-1.5 text-xs font-medium">
        <input id={id} type="checkbox" checked={value === true} onChange={(e) => onChange(e.target.checked)} /> {field.name}
      </label>
    );
  }
  if (field.type === "dropdown") {
    return (
      <div>
        {label}
        <select id={id} className={inputClass} value={String(value ?? "")} onChange={(e) => onChange(e.target.value || null)}>
          <option value="">Choose…</option>
          {(field.options.choices ?? []).map((c) => (
            <option key={c.id} value={c.id}>
              {c.label}
            </option>
          ))}
        </select>
      </div>
    );
  }
  return (
    <div>
      {label}
      <input
        id={id}
        className={inputClass}
        type={field.type === "integer" ? "number" : field.type === "date" ? "date" : field.type === "url" ? "url" : "text"}
        value={String(value ?? "")}
        onChange={(e) =>
          onChange(e.target.value === "" ? null : field.type === "integer" ? Number(e.target.value) : e.target.value)
        }
      />
    </div>
  );
}
