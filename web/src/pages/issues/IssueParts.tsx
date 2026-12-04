import { useMutation, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { useState, type FormEvent } from "react";

import { api, errorText } from "../../api/client";
import { keys, useProjectPeople } from "../../api/hooks";
import type { IssueDetail, IssueStatus, Priority } from "../../api/types";
import { PendingFiles, uploadFiles, type Limit } from "../../components/Files";
import { RichTextEditor } from "../../components/RichText";
import { Button } from "../../components/ui/Button";
import { Field, FormError } from "../../components/ui/Field";
import { Input, Select } from "../../components/ui/Input";
import { Modal } from "../../components/ui/Modal";
import { useToast } from "../../components/ui/Toast";
import { PRIORITIES } from "../cases/Priority";

export const ISSUE_STATUSES: { value: IssueStatus; label: string }[] = [
  { value: "new", label: "New" },
  { value: "in_progress", label: "In progress" },
  { value: "blocked", label: "Blocked" },
  { value: "resolved", label: "Resolved" },
  { value: "closed", label: "Closed" },
];

export const issueStatusLabel = (s: IssueStatus) =>
  ISSUE_STATUSES.find((x) => x.value === s)?.label ?? s;

const STATUS_STYLES: Record<IssueStatus, string> = {
  new: "bg-brand-soft text-brand border-transparent",
  in_progress: "bg-surface-2 text-fg border-border",
  blocked: "bg-danger-soft text-danger border-transparent",
  resolved: "bg-surface-2 text-muted border-border",
  closed: "bg-surface-2 text-muted border-border line-through decoration-1",
};

export function IssueStatusBadge({ status }: { status: IssueStatus }) {
  return (
    <span
      className={clsx(
        "inline-flex items-center rounded-full border px-2 py-0.5 text-xs font-medium whitespace-nowrap",
        STATUS_STYLES[status],
      )}
    >
      {issueStatusLabel(status)}
    </span>
  );
}

/** People an issue can be assigned to: active project members and admins. */
export function AssigneeSelect({
  projectId,
  id,
  value,
  onChange,
}: {
  projectId: string;
  id: string;
  value: string;
  onChange: (v: string) => void;
}) {
  const { data: members = [] } = useProjectPeople(projectId);
  return (
    <Select id={id} value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">Nobody</option>
      {members
        .filter((m) => m.is_active)
        .map((m) => (
          <option key={m.user_id} value={m.user_id}>
            {m.name}
          </option>
        ))}
    </Select>
  );
}

export const ISSUE_FILES: Limit = { max: 5, noun: "An issue" };

export interface IssueDraft {
  title: string;
  description: string;
  priority: Priority;
  assignee_id: string;
  due_date: string;
  estimate: string; // minutes, "" = not set
  time_spent: string;
}

const minutesOrNull = (v: string) => (v.trim() === "" ? null : Number(v));
const minutesText = (v: number | null | undefined) =>
  v === null || v === undefined ? "" : String(v);

/**
 * Create an issue (optionally linked to a result), or edit one.
 * `resultId`: the issue is created through POST /results/{id}/issues and linked to that result.
 */
export function IssueFormModal({
  projectId,
  issue,
  initial,
  resultId,
  title,
  onClose,
  onSaved,
}: {
  projectId: string;
  issue?: IssueDetail;
  initial?: Partial<IssueDraft>;
  resultId?: string;
  title?: string;
  onClose: () => void;
  onSaved: (issue: IssueDetail) => void;
}) {
  const [draft, setDraft] = useState<IssueDraft>({
    title: issue?.title ?? initial?.title ?? "",
    description: issue?.description ?? initial?.description ?? "",
    priority: issue?.priority ?? initial?.priority ?? "medium",
    assignee_id: issue?.assignee_id ?? initial?.assignee_id ?? "",
    due_date: issue?.due_date ?? initial?.due_date ?? "",
    estimate: issue
      ? minutesText(issue.estimate_minutes)
      : (initial?.estimate ?? ""),
    time_spent: issue
      ? minutesText(issue.time_spent_minutes)
      : (initial?.time_spent ?? ""),
  });
  const [files, setFiles] = useState<File[]>([]);
  const set = (patch: Partial<IssueDraft>) =>
    setDraft((d) => ({ ...d, ...patch }));
  const queryClient = useQueryClient();
  const toast = useToast();
  const save = useMutation({
    mutationFn: async () => {
      const { estimate, time_spent, ...rest } = draft;
      const body = {
        ...rest,
        assignee_id: draft.assignee_id || null,
        due_date: draft.due_date || null,
        estimate_minutes: minutesOrNull(estimate),
        time_spent_minutes: minutesOrNull(time_spent),
      };
      if (issue)
        return api<IssueDetail>(`/issues/${issue.id}`, {
          method: "PATCH",
          body,
        });
      const created = await (resultId
        ? api<IssueDetail>(`/results/${resultId}/issues`, {
            method: "POST",
            body: { issue: body },
          })
        : api<IssueDetail>(`/projects/${projectId}/issues`, {
            method: "POST",
            body,
          }));
      if (files.length) {
        const failed = await uploadFiles("issue", created.id, files);
        if (failed.length)
          toast(
            `${created.key} created, but these files didn't upload: ${failed.join(", ")}`,
            "error",
          );
      }
      return created;
    },
    onSuccess: (saved) => {
      queryClient.invalidateQueries({ queryKey: keys.issues(projectId) });
      queryClient.setQueryData(keys.issue(saved.id), saved);
      toast(issue ? `${saved.key} saved` : `${saved.key} created`);
      onSaved(saved);
    },
  });
  function submit(e: FormEvent) {
    e.preventDefault();
    save.mutate();
  }
  return (
    <Modal
      open
      wide
      onOpenChange={(open) => !open && onClose()}
      title={title ?? (issue ? `Edit ${issue.key}` : "New issue")}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button
            type="submit"
            form="issue-form"
            loading={save.isPending}
            disabled={!draft.title.trim()}
          >
            {issue ? "Save" : "Create issue"}
          </Button>
        </>
      }
    >
      <form id="issue-form" className="space-y-4" onSubmit={submit}>
        <FormError message={save.error ? errorText(save.error) : null} />
        <Field label="Title" htmlFor="issue-title">
          <Input
            id="issue-title"
            autoFocus
            required
            maxLength={500}
            value={draft.title}
            onChange={(e) => set({ title: e.target.value })}
          />
        </Field>
        <Field label="Description" htmlFor="issue-description">
          <RichTextEditor
            compact
            label="Description"
            projectId={projectId}
            allowImages={false}
            value={draft.description}
            onChange={(html) => set({ description: html })}
          />
        </Field>
        <div className="grid gap-4 sm:grid-cols-3">
          <Field label="Priority" htmlFor="issue-priority">
            <Select
              id="issue-priority"
              value={draft.priority}
              onChange={(e) => set({ priority: e.target.value as Priority })}
            >
              {PRIORITIES.map((p) => (
                <option key={p.value} value={p.value}>
                  {p.label}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="Assignee" htmlFor="issue-assignee">
            <AssigneeSelect
              id="issue-assignee"
              projectId={projectId}
              value={draft.assignee_id}
              onChange={(v) => set({ assignee_id: v })}
            />
          </Field>
          <Field label="Due date" htmlFor="issue-due">
            <Input
              id="issue-due"
              type="date"
              value={draft.due_date}
              onChange={(e) => set({ due_date: e.target.value })}
            />
          </Field>
          <Field label="Estimate (minutes)" htmlFor="issue-estimate">
            <Input
              id="issue-estimate"
              type="number"
              min={0}
              max={100000}
              value={draft.estimate}
              onChange={(e) => set({ estimate: e.target.value })}
            />
          </Field>
          <Field label="Time spent (minutes)" htmlFor="issue-time-spent">
            <Input
              id="issue-time-spent"
              type="number"
              min={0}
              max={100000}
              value={draft.time_spent}
              onChange={(e) => set({ time_spent: e.target.value })}
            />
          </Field>
        </div>
        {!issue && (
          <Field label="Files">
            <PendingFiles
              files={files}
              onChange={setFiles}
              limit={ISSUE_FILES}
            />
          </Field>
        )}
      </form>
    </Modal>
  );
}

/** Change an issue's status, with an optional resolution comment kept in its history. */
export function TransitionModal({
  issue,
  onClose,
  onSaved,
}: {
  issue: IssueDetail;
  onClose: () => void;
  onSaved: (issue: IssueDetail) => void;
}) {
  const [status, setStatus] = useState<IssueStatus>(
    issue.status === "new" ? "in_progress" : issue.status,
  );
  const [comment, setComment] = useState("");
  const queryClient = useQueryClient();
  const save = useMutation({
    mutationFn: () =>
      api<IssueDetail>(`/issues/${issue.id}/transition`, {
        method: "POST",
        body: { status, comment },
      }),
    onSuccess: (saved) => {
      queryClient.invalidateQueries({
        queryKey: keys.issues(issue.project_id),
      });
      queryClient.setQueryData(keys.issue(saved.id), saved);
      onSaved(saved);
    },
  });
  return (
    <Modal
      open
      onOpenChange={(open) => !open && onClose()}
      title={`Change status of ${issue.key}`}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button
            loading={save.isPending}
            disabled={status === issue.status && !comment.trim()}
            onClick={() => save.mutate()}
          >
            Save
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <FormError message={save.error ? errorText(save.error) : null} />
        <Field label="Status" htmlFor="issue-status">
          <Select
            id="issue-status"
            value={status}
            onChange={(e) => setStatus(e.target.value as IssueStatus)}
          >
            {ISSUE_STATUSES.map((s) => (
              <option key={s.value} value={s.value}>
                {s.label}
              </option>
            ))}
          </Select>
        </Field>
        <Field
          label="Comment"
          htmlFor="issue-comment"
          hint="Optional. For example how it was fixed, or why it's closed. Kept in the history."
        >
          <RichTextEditor
            compact
            label="Comment"
            projectId={issue.project_id}
            allowImages={false}
            value={comment}
            onChange={setComment}
          />
        </Field>
      </div>
    </Modal>
  );
}
