import { useMutation, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import {
  AlertTriangle,
  Bug,
  Clock,
  Link2,
  FileText,
  Lock,
  Paperclip,
  Pencil,
  Trash2,
  UserRound,
  X,
} from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";

import { api, errorText } from "../../api/client";
import {
  keys,
  useApplicableFields,
  useCustomFields,
  useIssues,
  useMe,
  useRunCase,
  useStatusMap,
} from "../../api/hooks";
import type {
  CustomField,
  CustomValues,
  ResultStatus,
  RunCaseDetail,
  RunResult,
} from "../../api/types";
import {
  compactValues,
  CustomFieldsForm,
  CustomFieldsView,
  missingRequired,
} from "../../components/CustomFields";
import { CommentEditor } from "../../components/Comments";
import { RichTextView } from "../../components/RichText";
import { Button } from "../../components/ui/Button";
import { FormError } from "../../components/ui/Field";
import { Input, Select } from "../../components/ui/Input";
import { Modal } from "../../components/ui/Modal";
import { Spinner } from "../../components/ui/Spinner";
import { useToast } from "../../components/ui/Toast";
import { formatBytes, formatDateTime, formatMinutes } from "../../lib/format";
import { can } from "../../lib/perms";
import { IssueFormModal, IssueStatusBadge } from "../issues/IssueParts";
import { rawAttachmentUrl, uploadAttachment } from "../../lib/upload";
import { StepsTable } from "../cases/CaseDetailPane";
import { PriorityBadge } from "../cases/Priority";
import { StatusPill } from "./Status";

const MAX_RESULT_FILES = 10;

interface Props {
  runCaseId: string;
  projectId: string;
  onClose: () => void;
}

export function RunCasePanel({ runCaseId, projectId, onClose }: Props) {
  const { data: rc, isPending, error } = useRunCase(runCaseId);
  const { list: statuses, byId } = useStatusMap();
  const { data: allFields = [] } = useCustomFields();
  const { data: me } = useMe();
  const canIssue = can(me, projectId, "issue.edit");
  const queryClient = useQueryClient();
  const byPosition = (a: CustomField, b: CustomField) =>
    a.position - b.position;
  const caseFields = allFields
    .filter((f) => f.entity === "case")
    .sort(byPosition);
  const resultFields = allFields
    .filter((f) => f.entity === "result")
    .sort(byPosition);

  function afterChange(detail: RunCaseDetail) {
    queryClient.setQueryData(keys.runCase(detail.id), detail);
    queryClient.invalidateQueries({ queryKey: keys.runCases(detail.run_id) });
    queryClient.invalidateQueries({ queryKey: keys.run(detail.run_id) });
    queryClient.invalidateQueries({ queryKey: keys.runs(projectId) });
    queryClient.invalidateQueries({ queryKey: keys.cases(projectId) });
    queryClient.invalidateQueries({ queryKey: keys.myWork });
  }

  if (isPending) {
    return (
      <div className="flex h-full items-center justify-center">
        <Spinner className="size-6" />
      </div>
    );
  }
  if (error || !rc) {
    return (
      <div className="p-5 text-sm text-muted">
        This test case can't be shown.{" "}
        <button className="text-brand underline" onClick={onClose}>
          Close
        </button>
      </div>
    );
  }

  return (
    <div className="flex h-full flex-col">
      <div className="flex items-start gap-2 border-b border-border px-5 py-3">
        <div className="min-w-0 flex-1">
          <p className="text-xs font-medium text-muted">
            {rc.key} · {rc.suite_name} › {rc.section_name}
          </p>
          <h2 className="mt-0.5 text-base font-semibold break-words">
            {rc.title}
          </h2>
          <div className="mt-1.5 flex flex-wrap items-center gap-2 text-xs text-muted">
            <StatusPill status={byId.get(rc.status_id)} />
            <PriorityBadge priority={rc.priority} />
            <span>
              {rc.assignee_name
                ? `Assigned to ${rc.assignee_name}`
                : "Unassigned"}
            </span>
            {rc.estimate_minutes ? (
              <span>Estimate {formatMinutes(rc.estimate_minutes)}</span>
            ) : null}
          </div>
        </div>
        <Button
          size="sm"
          variant="ghost"
          aria-label="Close test case"
          onClick={onClose}
        >
          <X className="size-4" />
        </Button>
      </div>

      <div className="flex-1 space-y-6 overflow-y-auto px-5 py-4">
        {(rc.version_no < rc.latest_version_no || rc.case_deleted) && (
          <p className="flex gap-2 rounded-md border border-border bg-surface-2 px-3 py-2 text-xs">
            <AlertTriangle className="size-4 shrink-0 text-muted" />
            {rc.case_deleted
              ? "This test case has since been deleted. The run keeps the version shown here."
              : `This run uses version ${rc.version_no}. The case has since changed (now version ${rc.latest_version_no}).`}
          </p>
        )}

        {rc.run_locked ? (
          <p className="flex items-center gap-2 rounded-md border border-border bg-surface-2 px-3 py-2 text-sm">
            <Lock className="size-4 text-muted" /> This run is locked. Results
            can't be added or changed.
          </p>
        ) : !(can(me, projectId, "test_run.edit") || rc.assignee_id === me?.user.id) ? (
          <p className="flex items-center gap-2 rounded-md border border-border bg-surface-2 px-3 py-2 text-sm">
            <UserRound className="size-4 text-muted" />
            {rc.assignee_name
              ? `Assigned to ${rc.assignee_name}. Only they or a Lead can record results.`
              : "Not assigned yet. Ask a Lead to assign it to you to record results."}
          </p>
        ) : (
          <AddResult
            rc={rc}
            statuses={statuses}
            projectId={projectId}
            onSaved={afterChange}
          />
        )}

        <section>
          <h3 className="mb-1.5 text-sm font-semibold">Preconditions</h3>
          <RichTextView html={rc.preconditions} empty="None" />
        </section>
        <section>
          <h3 className="mb-1.5 text-sm font-semibold">Steps</h3>
          <StepsTable steps={rc.steps} />
        </section>
        {Object.keys(rc.case_custom_values ?? {}).length > 0 && (
          <section>
            <h3 className="mb-1.5 text-sm font-semibold">Additional fields</h3>
            <CustomFieldsView
              fields={caseFields}
              values={rc.case_custom_values}
            />
          </section>
        )}

        <section>
          <h3 className="mb-2 text-sm font-semibold">
            Results ({rc.results.length})
          </h3>
          {rc.results.length === 0 ? (
            <p className="text-sm text-muted italic">No results yet.</p>
          ) : (
            <ol className="space-y-3">
              {rc.results.map((r) => (
                <ResultItem
                  key={r.id}
                  result={r}
                  statuses={statuses}
                  byId={byId}
                  projectId={projectId}
                  resultFields={resultFields}
                  onSaved={afterChange}
                  rc={rc}
                  canIssue={canIssue}
                />
              ))}
            </ol>
          )}
        </section>
      </div>
    </div>
  );
}

function StatusChoice({
  statuses,
  value,
  onChange,
}: {
  statuses: ResultStatus[];
  value: string;
  onChange: (id: string) => void;
}) {
  return (
    <div className="flex flex-wrap gap-2" role="radiogroup" aria-label="Result">
      {statuses
        .filter((s) => s.system_key !== "untested")
        .map((s) => {
          const active = value === s.id;
          return (
            <button
              key={s.id}
              type="button"
              role="radio"
              aria-checked={active}
              onClick={() => onChange(s.id)}
              className={clsx(
                "inline-flex items-center gap-1.5 rounded-md border px-3 py-1.5 text-sm font-medium",
                active ? "text-white" : "border-border hover:bg-surface-2",
              )}
              style={
                active
                  ? { backgroundColor: s.color, borderColor: s.color }
                  : undefined
              }
            >
              {!active && (
                <span
                  className="size-2 rounded-full"
                  style={{ backgroundColor: s.color }}
                  aria-hidden
                />
              )}
              {s.name}
            </button>
          );
        })}
    </div>
  );
}

function FilePicker({
  files,
  onChange,
}: {
  files: File[];
  onChange: (f: File[]) => void;
}) {
  return (
    <div className="space-y-1.5">
      {files.length > 0 && (
        <ul className="space-y-1">
          {files.map((f, i) => (
            <li
              key={`${f.name}-${i}`}
              className="flex items-center gap-2 text-sm"
            >
              <FileText className="size-4 text-muted" />
              <span className="min-w-0 flex-1 truncate">{f.name}</span>
              <span className="text-xs text-muted">{formatBytes(f.size)}</span>
              <button
                type="button"
                aria-label={`Remove ${f.name}`}
                onClick={() => onChange(files.filter((_, j) => j !== i))}
                className="rounded p-0.5 text-muted hover:bg-surface-2"
              >
                <X className="size-3.5" />
              </button>
            </li>
          ))}
        </ul>
      )}
      {files.length < MAX_RESULT_FILES && (
        <label className="inline-flex cursor-pointer items-center gap-1.5 text-sm font-medium text-brand hover:underline">
          <Paperclip className="size-3.5" /> Attach screenshots or logs
          <input
            type="file"
            multiple
            hidden
            aria-label="Attach files to result"
            onChange={(e) => {
              const picked = Array.from(e.target.files ?? []).filter(
                (f) => f.size > 0 && f.size <= 25 * 1024 * 1024,
              );
              onChange([...files, ...picked].slice(0, MAX_RESULT_FILES));
              e.target.value = "";
            }}
          />
        </label>
      )}
    </div>
  );
}

async function uploadResultFiles(
  resultId: string,
  files: File[],
): Promise<string[]> {
  const failed: string[] = [];
  for (const f of files) {
    try {
      await uploadAttachment("result", resultId, f);
    } catch {
      failed.push(f.name);
    }
  }
  return failed;
}

function AddResult({
  rc,
  statuses,
  projectId,
  onSaved,
}: {
  rc: RunCaseDetail;
  statuses: ResultStatus[];
  projectId: string;
  onSaved: (d: RunCaseDetail) => void;
}) {
  const toast = useToast();
  const [statusId, setStatusId] = useState("");
  const [comment, setComment] = useState("");
  const [time, setTime] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [editorKey, setEditorKey] = useState(0);
  const fields = useApplicableFields("result", projectId);
  const [values, setValues] = useState<CustomValues>({});
  const missing = missingRequired(fields, values);

  const add = useMutation({
    mutationFn: async () => {
      let detail = await api<RunCaseDetail>(`/run-cases/${rc.id}/results`, {
        method: "POST",
        body: {
          status_id: statusId,
          comment,
          time_spent_min: time === "" ? null : Number(time),
          custom_values: compactValues(values),
        },
      });
      if (files.length) {
        const failed = await uploadResultFiles(detail.results[0].id, files);
        if (failed.length)
          toast(
            `The result was saved, but these files didn't upload: ${failed.join(", ")}`,
            "error",
          );
        detail = await api<RunCaseDetail>(`/run-cases/${rc.id}`);
      }
      return detail;
    },
    onSuccess: (detail) => {
      toast(
        `${rc.key}: ${statuses.find((s) => s.id === statusId)?.name ?? "result"} recorded`,
      );
      setStatusId("");
      setComment("");
      setTime("");
      setFiles([]);
      setValues({});
      setEditorKey((k) => k + 1);
      onSaved(detail);
    },
  });

  return (
    <section className="space-y-3 rounded-lg border border-border p-4">
      <h3 className="text-sm font-semibold">Add result</h3>
      <FormError message={add.error ? errorText(add.error) : null} />
      <StatusChoice
        statuses={statuses}
        value={statusId}
        onChange={setStatusId}
      />
      <CommentEditor
        key={editorKey}
        projectId={projectId}
        label="Result comment"
        value={comment}
        onChange={setComment}
        placeholder="What happened? Optional. Type @ to mention someone."
      />
      <CustomFieldsForm
        key={`cf-${editorKey}`}
        fields={fields}
        values={values}
        onChange={setValues}
        projectId={projectId}
        idPrefix={`result-cf-${rc.id}`}
      />
      <div className="flex flex-wrap items-end gap-4">
        <label className="text-sm">
          <span className="mb-1 block font-medium">Time spent (minutes)</span>
          <Input
            type="number"
            min={0}
            max={100000}
            className="w-32"
            value={time}
            onChange={(e) => setTime(e.target.value)}
            aria-label="Time spent (minutes)"
          />
        </label>
        <div className="flex-1">
          <FilePicker files={files} onChange={setFiles} />
        </div>
        <Button
          loading={add.isPending}
          disabled={!statusId || missing.length > 0}
          title={missing.length ? `Fill in ${missing.join(", ")}` : undefined}
          onClick={() => add.mutate()}
        >
          Add result
        </Button>
      </div>
    </section>
  );
}

function ResultItem({
  result,
  statuses,
  byId,
  projectId,
  resultFields,
  onSaved,
  rc,
  canIssue,
}: {
  result: RunResult;
  statuses: ResultStatus[];
  byId: Map<string, ResultStatus>;
  projectId: string;
  resultFields: CustomField[];
  onSaved: (d: RunCaseDetail) => void;
  rc: RunCaseDetail;
  canIssue: boolean;
}) {
  const queryClient = useQueryClient();
  const [issueDialog, setIssueDialog] = useState<"new" | "link" | null>(null);
  const statusKey = byId.get(result.status_id)?.system_key;
  const issueWorthy = statusKey === "failed" || statusKey === "blocked";
  const afterIssue = () => {
    setIssueDialog(null);
    queryClient.invalidateQueries({ queryKey: keys.runCase(rc.id) });
  };
  const applicable = useApplicableFields("result", projectId);
  const [values, setValues] = useState<CustomValues>(
    result.custom_values ?? {},
  );
  const toast = useToast();
  const [editing, setEditing] = useState(false);
  const [statusId, setStatusId] = useState(result.status_id);
  const [comment, setComment] = useState(result.comment);
  const [time, setTime] = useState(result.time_spent_min?.toString() ?? "");

  const save = useMutation({
    mutationFn: () =>
      api<RunCaseDetail>(`/results/${result.id}`, {
        method: "PATCH",
        body: {
          status_id: statusId,
          comment,
          time_spent_min: time === "" ? null : Number(time),
          ...(JSON.stringify(values) !==
          JSON.stringify(result.custom_values ?? {})
            ? { custom_values: compactValues(values) }
            : {}),
        },
      }),
    onSuccess: (d) => {
      setEditing(false);
      toast("Result updated");
      onSaved(d);
    },
  });
  const remove = useMutation({
    mutationFn: () =>
      api<RunCaseDetail>(`/results/${result.id}`, { method: "DELETE" }),
    onSuccess: (d) => {
      toast("Result deleted");
      onSaved(d);
    },
    onError: (e) => toast(errorText(e), "error"),
  });

  return (
    <li className="rounded-md border border-border p-3">
      <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
        <StatusPill status={byId.get(result.status_id)} />
        <span className="font-medium text-fg">
          {result.created_by_name ?? "Someone"}
        </span>
        <span>{formatDateTime(result.created_at)}</span>
        {result.updated_at !== result.created_at && <span>(edited)</span>}
        {result.time_spent_min !== null && (
          <span className="inline-flex items-center gap-1">
            <Clock className="size-3" />{" "}
            {formatMinutes(result.time_spent_min) || "0m"}
          </span>
        )}
        {result.can_edit && !editing && (
          <span className="ml-auto flex gap-1">
            <button
              type="button"
              aria-label="Edit result"
              onClick={() => setEditing(true)}
              className="rounded p-1 hover:bg-surface-2 hover:text-fg"
            >
              <Pencil className="size-3.5" />
            </button>
            <button
              type="button"
              aria-label="Delete result"
              onClick={() =>
                window.confirm(
                  "Delete this result? The case's status goes back to the result before it.",
                ) && remove.mutate()
              }
              className="rounded p-1 hover:bg-surface-2 hover:text-danger"
            >
              <Trash2 className="size-3.5" />
            </button>
          </span>
        )}
      </div>
      {editing ? (
        <div className="mt-3 space-y-3">
          <FormError message={save.error ? errorText(save.error) : null} />
          <StatusChoice
            statuses={statuses}
            value={statusId}
            onChange={setStatusId}
          />
          <CommentEditor
            projectId={projectId}
            label="Edit result comment"
            value={comment}
            onChange={setComment}
            placeholder="Type @ to mention someone."
          />
          <CustomFieldsForm
            fields={applicable}
            values={values}
            onChange={setValues}
            projectId={projectId}
            idPrefix={`edit-result-cf-${result.id}`}
          />
          <div className="flex items-center gap-2">
            <Input
              type="number"
              min={0}
              className="w-32"
              aria-label="Edit time spent (minutes)"
              value={time}
              onChange={(e) => setTime(e.target.value)}
            />
            <span className="mr-auto text-xs text-muted">minutes</span>
            <Button
              size="sm"
              variant="secondary"
              onClick={() => setEditing(false)}
            >
              Cancel
            </Button>
            <Button
              size="sm"
              loading={save.isPending}
              onClick={() => save.mutate()}
            >
              Save
            </Button>
          </div>
        </div>
      ) : (
        <>
          {result.comment && (
            <RichTextView html={result.comment} className="mt-2" />
          )}
          {Object.keys(result.custom_values ?? {}).length > 0 && (
            <div className="mt-2">
              <CustomFieldsView
                fields={resultFields}
                values={result.custom_values}
              />
            </div>
          )}
          {result.files.length > 0 && (
            <ul className="mt-2 flex flex-wrap gap-x-4 gap-y-1">
              {result.files.map((f) => (
                <li key={f.id}>
                  <a
                    href={rawAttachmentUrl(f.id)}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 text-sm text-brand hover:underline"
                  >
                    <Paperclip className="size-3.5" /> {f.filename}
                  </a>
                </li>
              ))}
            </ul>
          )}
          {(result.issues.length > 0 || (canIssue && issueWorthy)) && (
            <div className="mt-2 flex flex-wrap items-center gap-2">
              {result.issues.map((i) => (
                <Link
                  key={i.id}
                  to={`/projects/${projectId}/issues?issue=${i.id}`}
                  className="inline-flex items-center gap-1.5 rounded-md border border-border px-2 py-1 text-xs hover:bg-surface-2"
                >
                  <Bug className="size-3.5 text-muted" aria-hidden />
                  <span className="font-medium">{i.key}</span>
                  <span className="max-w-48 truncate">{i.title}</span>
                  <IssueStatusBadge status={i.status} />
                </Link>
              ))}
              {canIssue && issueWorthy && (
                <>
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={() => setIssueDialog("new")}
                  >
                    <Bug className="size-4" /> Add issue
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => setIssueDialog("link")}
                  >
                    <Link2 className="size-4" /> Link existing
                  </Button>
                </>
              )}
            </div>
          )}
        </>
      )}
      {issueDialog === "new" && (
        <IssueFormModal
          projectId={projectId}
          resultId={result.id}
          title={`Add issue for ${rc.key}`}
          initial={{
            title:
              `${rc.key} ${(byId.get(result.status_id)?.name ?? "failed").toLowerCase()} in ${rc.run_key}: ${rc.title}`.slice(
                0,
                500,
              ),
            description: result.comment,
            priority: rc.priority,
          }}
          onClose={() => setIssueDialog(null)}
          onSaved={afterIssue}
        />
      )}
      {issueDialog === "link" && (
        <LinkIssueModal
          projectId={projectId}
          resultId={result.id}
          exclude={result.issues.map((i) => i.id)}
          onClose={() => setIssueDialog(null)}
          onLinked={afterIssue}
        />
      )}
    </li>
  );
}

function LinkIssueModal({
  projectId,
  resultId,
  exclude,
  onClose,
  onLinked,
}: {
  projectId: string;
  resultId: string;
  exclude: string[];
  onClose: () => void;
  onLinked: () => void;
}) {
  const issues = useIssues(projectId, {
    status: ["new", "in_progress", "blocked"],
  });
  const [issueId, setIssueId] = useState("");
  const toast = useToast();
  const queryClient = useQueryClient();
  const link = useMutation({
    mutationFn: () =>
      api(`/results/${resultId}/issues`, {
        method: "POST",
        body: { issue_id: issueId },
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: keys.issues(projectId) });
      toast("Issue linked");
      onLinked();
    },
  });
  const choices = (issues.data?.items ?? []).filter(
    (i) => !exclude.includes(i.id),
  );
  return (
    <Modal
      open
      onOpenChange={(o) => !o && onClose()}
      title="Link an existing issue"
      description="For example when the same bug breaks several test cases."
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button
            disabled={!issueId}
            loading={link.isPending}
            onClick={() => link.mutate()}
          >
            Link issue
          </Button>
        </>
      }
    >
      <FormError message={link.error ? errorText(link.error) : null} />
      {issues.isPending ? (
        <Spinner />
      ) : choices.length ? (
        <Select
          aria-label="Issue"
          value={issueId}
          onChange={(e) => setIssueId(e.target.value)}
        >
          <option value="">Choose an open issue…</option>
          {choices.map((i) => (
            <option key={i.id} value={i.id}>
              {i.key} · {i.title}
            </option>
          ))}
        </Select>
      ) : (
        <p className="text-sm text-muted">There are no open issues to link.</p>
      )}
    </Modal>
  );
}
