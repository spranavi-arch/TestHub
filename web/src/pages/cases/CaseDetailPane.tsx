import { useMutation, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { Clock, Pencil, Trash2, X } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";

import { api, errorText } from "../../api/client";
import {
  fieldsFor,
  keys,
  useCase,
  useCustomFields,
  useFieldSets,
  useVersion,
  useVersions,
} from "../../api/hooks";
import { CustomFieldsView } from "../../components/CustomFields";
import type { Step, Suite } from "../../api/types";
import { Comments } from "../../components/Comments";
import { RichTextView } from "../../components/RichText";
import { Button } from "../../components/ui/Button";
import { FormError } from "../../components/ui/Field";
import { Modal } from "../../components/ui/Modal";
import { Spinner } from "../../components/ui/Spinner";
import { useToast } from "../../components/ui/Toast";
import { formatDateTime, formatMinutes, timeAgo } from "../../lib/format";
import { CaseFiles } from "./CaseFiles";
import { PriorityBadge } from "./Priority";
import { CompareModal } from "./VersionDiff";

interface Props {
  caseId: string;
  projectId: string;
  suites: Suite[];
  canEdit: boolean;
  canDelete: boolean;
  onEdit: () => void;
  onClose: () => void;
}

export function StepsTable({ steps }: { steps: Step[] }) {
  if (!steps.length)
    return <p className="text-sm text-muted italic">No steps.</p>;
  return (
    <ol className="divide-y divide-border rounded-md border border-border">
      {steps.map((step, i) => (
        <li
          key={i}
          className="grid grid-cols-[1.75rem_1fr] gap-2 px-3 py-2.5 sm:grid-cols-[1.75rem_1fr_1fr]"
        >
          <span className="text-sm text-muted tabular-nums">{i + 1}</span>
          <RichTextView html={step.instruction} empty="No instruction" />
          <div className="col-start-2 sm:col-start-3">
            <p className="mb-0.5 text-xs font-medium text-muted sm:hidden">
              Expected
            </p>
            <RichTextView html={step.expected} empty="No expected result" />
          </div>
        </li>
      ))}
    </ol>
  );
}

/** A link when it's a web address, plain text (e.g. JIRA-123) otherwise. */
export function UserStory({ value }: { value: string }) {
  if (/^https?:\/\//i.test(value))
    return (
      <a
        href={value}
        target="_blank"
        rel="noopener noreferrer"
        className="break-all text-brand underline-offset-2 hover:underline"
      >
        {value}
      </a>
    );
  return <span className="break-words">{value}</span>;
}

function Meta({
  label,
  children,
}: {
  label: string;
  children: React.ReactNode;
}) {
  return (
    <div>
      <dt className="text-xs text-muted">{label}</dt>
      <dd className="mt-0.5 text-sm">{children}</dd>
    </div>
  );
}

export function CaseDetailPane({
  caseId,
  projectId,
  suites,
  canEdit,
  canDelete,
  onEdit,
  onClose,
}: Props) {
  const { data: testCase, isPending, error } = useCase(caseId);
  const [tab, setTab] = useState<"details" | "comments" | "history">("details");
  const [confirmDelete, setConfirmDelete] = useState(false);
  const queryClient = useQueryClient();
  const toast = useToast();

  const remove = useMutation({
    mutationFn: () => api(`/cases/${caseId}`, { method: "DELETE" }),
    onSuccess: () => {
      toast(`${testCase?.key} deleted`);
      queryClient.invalidateQueries({ queryKey: keys.cases(projectId) });
      queryClient.invalidateQueries({ queryKey: keys.suites(projectId) });
      setConfirmDelete(false);
      onClose();
    },
  });

  if (isPending) {
    return (
      <div className="flex h-full items-center justify-center">
        <Spinner className="size-6" />
      </div>
    );
  }
  if (error || !testCase) {
    return (
      <div className="p-5 text-sm text-muted">
        This test case can't be shown. It may have been deleted.{" "}
        <button className="text-brand underline" onClick={onClose}>
          Close
        </button>
      </div>
    );
  }

  const suite = suites.find((s) => s.id === testCase.suite_id);
  const section = suite?.sections.find((s) => s.id === testCase.section_id);

  return (
    <div className="flex h-full flex-col">
      <div className="flex items-start gap-2 border-b border-border px-5 py-3">
        <div className="min-w-0 flex-1">
          <p className="text-xs font-medium text-muted">
            {testCase.key} · {suite?.name} › {section?.name}
          </p>
          <h2 className="mt-0.5 text-base font-semibold break-words">
            {testCase.title}
          </h2>
        </div>
        {canEdit && (
          <Button size="sm" variant="secondary" onClick={onEdit}>
            <Pencil className="size-3.5" /> Edit
          </Button>
        )}
        {canDelete && (
          <Button
            size="sm"
            variant="ghost"
            aria-label="Delete test case"
            onClick={() => setConfirmDelete(true)}
          >
            <Trash2 className="size-4" />
          </Button>
        )}
        <Button
          size="sm"
          variant="ghost"
          aria-label="Close test case"
          onClick={onClose}
        >
          <X className="size-4" />
        </Button>
      </div>
      <div
        className="flex gap-4 border-b border-border px-5 text-sm"
        role="tablist"
      >
        {(["details", "comments", "history"] as const).map((t) => (
          <button
            key={t}
            role="tab"
            aria-selected={tab === t}
            onClick={() => setTab(t)}
            className={clsx(
              "-mb-px border-b-2 py-2 font-medium",
              tab === t
                ? "border-brand text-fg"
                : "border-transparent text-muted hover:text-fg",
            )}
          >
            {t === "details"
              ? "Details"
              : t === "comments"
                ? "Comments"
                : `History (${testCase.version_no})`}
          </button>
        ))}
      </div>
      <div className="flex-1 overflow-y-auto px-5 py-4">
        {tab === "details" ? (
          <div className="space-y-5">
            <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <Meta label="Priority">
                <PriorityBadge priority={testCase.priority} />
              </Meta>
              <Meta label="Type">{testCase.type_name ?? "—"}</Meta>
              <Meta label="Estimate">
                {formatMinutes(testCase.estimate_minutes) || "—"}
              </Meta>
              <Meta label="Version">{testCase.version_no}</Meta>
            </dl>
            <section>
              <h3 className="mb-1.5 text-sm font-semibold">Preconditions</h3>
              <RichTextView html={testCase.preconditions} empty="None" />
            </section>
            <section>
              <h3 className="mb-1.5 text-sm font-semibold">Steps</h3>
              <div className="mb-1 hidden grid-cols-[1.75rem_1fr_1fr] gap-2 px-3 text-xs font-medium text-muted sm:grid">
                <span />
                <span>Step</span>
                <span>Expected result</span>
              </div>
              <StepsTable steps={testCase.steps} />
            </section>
            <CaseFieldValues
              projectId={projectId}
              fieldSetId={testCase.field_set_id}
              values={testCase.custom_values}
            />
            <dl className="grid grid-cols-2 gap-3">
              <Meta label="Automated">
                {testCase.is_automated ? "Yes" : "No"}
              </Meta>
              <Meta label="User story">
                {testCase.user_story ? (
                  <UserStory value={testCase.user_story} />
                ) : (
                  "—"
                )}
              </Meta>
            </dl>
            {(testCase.external_id || testCase.automation_id) && (
              <dl className="grid grid-cols-2 gap-3">
                <Meta label="External ID">{testCase.external_id ?? "—"}</Meta>
                <Meta label="Automation ID">
                  <span className="break-all">
                    {testCase.automation_id ?? "—"}
                  </span>
                </Meta>
              </dl>
            )}
            {(testCase.references.length > 0 ||
              testCase.requirements.length > 0) && (
              <dl className="grid grid-cols-2 gap-3">
                {testCase.references.length > 0 && (
                  <Meta label="References">
                    <span className="break-words">
                      {testCase.references.join(", ")}
                    </span>
                  </Meta>
                )}
                {testCase.requirements.length > 0 && (
                  <Meta label="Requirements">
                    <span className="flex flex-col gap-0.5">
                      {testCase.requirements.map((r) => (
                        <Link
                          key={r.id}
                          to={`/projects/${projectId}/requirements?requirement=${r.id}`}
                          className="text-brand hover:underline"
                        >
                          {r.key} {r.name}
                        </Link>
                      ))}
                    </span>
                  </Meta>
                )}
              </dl>
            )}
            <section>
              <h3 className="mb-1.5 text-sm font-semibold">Files</h3>
              <CaseFiles caseId={testCase.id} canEdit={canEdit} compact />
            </section>
            <p className="text-xs text-muted">
              Created by {testCase.created_by_name ?? "someone"} on{" "}
              {formatDateTime(testCase.created_at)}. Last changed{" "}
              {timeAgo(testCase.updated_at)}
              {testCase.updated_by_name
                ? ` by ${testCase.updated_by_name}`
                : ""}
              .
            </p>
          </div>
        ) : tab === "comments" ? (
          <Comments projectId={projectId} ownerType="case" ownerId={caseId} />
        ) : (
          <History caseId={caseId} current={testCase.version_no} />
        )}
      </div>
      <Modal
        open={confirmDelete}
        onOpenChange={setConfirmDelete}
        title={`Delete ${testCase.key}?`}
        footer={
          <>
            <Button variant="secondary" onClick={() => setConfirmDelete(false)}>
              Cancel
            </Button>
            <Button
              variant="danger"
              loading={remove.isPending}
              onClick={() => remove.mutate()}
            >
              Delete test case
            </Button>
          </>
        }
      >
        <FormError message={remove.error ? errorText(remove.error) : null} />
        <p className="text-sm">
          The test case goes to the recycle bin. Test runs that already include
          it keep the version they ran.
        </p>
      </Modal>
    </div>
  );
}

function History({ caseId, current }: { caseId: string; current: number }) {
  const { data: versions, isPending } = useVersions(caseId);
  const [open, setOpen] = useState<number | null>(null);
  const [picked, setPicked] = useState<number[]>([]);
  const [comparing, setComparing] = useState(false);
  if (isPending) return <Spinner className="size-5" />;
  const toggle = (n: number) =>
    setPicked((p) =>
      p.includes(n) ? p.filter((x) => x !== n) : [...p, n].slice(-2),
    );
  const [from, to] = [...picked].sort((x, y) => x - y);
  return (
    <>
      {(versions?.length ?? 0) > 1 && (
        <div className="mb-3 flex items-center gap-3 text-sm">
          <span className="text-muted">
            {picked.length < 2
              ? "Tick two versions to compare them."
              : `Versions ${from} and ${to} selected.`}
          </span>
          <Button
            size="sm"
            variant="secondary"
            className="ml-auto"
            disabled={picked.length !== 2}
            onClick={() => setComparing(true)}
          >
            Compare
          </Button>
        </div>
      )}
      <ol className="space-y-1">
        {versions?.map((v) => (
          <li key={v.version_no} className="flex items-center gap-1">
            {(versions?.length ?? 0) > 1 && (
              <input
                type="checkbox"
                className="ml-2 size-4 accent-brand"
                aria-label={`Select version ${v.version_no} to compare`}
                checked={picked.includes(v.version_no)}
                onChange={() => toggle(v.version_no)}
              />
            )}
            <button
              onClick={() => setOpen(v.version_no)}
              className="flex w-full items-center gap-3 rounded-md px-2 py-2 text-left text-sm hover:bg-surface-2"
            >
              <span className="w-10 font-medium tabular-nums">
                v{v.version_no}
              </span>
              <span className="min-w-0 flex-1 truncate">{v.title}</span>
              <span className="flex items-center gap-1 text-xs whitespace-nowrap text-muted">
                <Clock className="size-3" /> {v.created_by_name ?? "someone"},{" "}
                {timeAgo(v.created_at)}
              </span>
              {v.version_no === current && (
                <span className="rounded bg-brand-soft px-1.5 py-0.5 text-xs font-medium text-brand">
                  current
                </span>
              )}
            </button>
          </li>
        ))}
      </ol>
      <p className="mt-3 text-xs text-muted">
        Versions can't be changed. Test runs show the version that was executed.
      </p>
      {comparing && from !== undefined && to !== undefined && (
        <CompareModal
          caseId={caseId}
          from={from}
          to={to}
          onClose={() => setComparing(false)}
        />
      )}
      {open !== null && (
        <VersionModal
          caseId={caseId}
          versionNo={open}
          onClose={() => setOpen(null)}
        />
      )}
    </>
  );
}

function VersionModal({
  caseId,
  versionNo,
  onClose,
}: {
  caseId: string;
  versionNo: number;
  onClose: () => void;
}) {
  const { data: v } = useVersion(caseId, versionNo);
  return (
    <Modal
      open
      wide
      onOpenChange={(o) => !o && onClose()}
      title={`Version ${versionNo}`}
      description={
        v
          ? `${v.created_by_name ?? "Someone"}, ${formatDateTime(v.created_at)}`
          : undefined
      }
    >
      {!v ? (
        <Spinner className="size-5" />
      ) : (
        <div className="space-y-4">
          <h3 className="font-semibold">{v.title}</h3>
          <dl className="grid grid-cols-3 gap-3">
            <Meta label="Priority">
              <PriorityBadge priority={v.priority} />
            </Meta>
            <Meta label="Type">{v.type_name ?? "—"}</Meta>
            <Meta label="Estimate">
              {formatMinutes(v.estimate_minutes) || "—"}
            </Meta>
          </dl>
          <section>
            <h4 className="mb-1.5 text-sm font-semibold">Preconditions</h4>
            <RichTextView html={v.preconditions} empty="None" />
          </section>
          <section>
            <h4 className="mb-1.5 text-sm font-semibold">Steps</h4>
            <StepsTable steps={v.steps} />
          </section>
          <VersionFieldValues values={v.custom_values} />
        </div>
      )}
    </Modal>
  );
}

/** The case's custom fields (those that apply to it), with empty ones shown as "Not set". */
function CaseFieldValues({
  projectId,
  fieldSetId,
  values,
}: {
  projectId: string;
  fieldSetId: string | null;
  values: Record<string, unknown>;
}) {
  const { data: all = [] } = useCustomFields();
  const { data: sets = [] } = useFieldSets();
  const fields = fieldsFor(all, "case", projectId, fieldSetId);
  const setName = sets.find((s) => s.id === fieldSetId)?.name;
  if (!fields.length && !setName) return null;
  return (
    <section>
      <h3 className="mb-1.5 text-sm font-semibold">
        Additional fields
        {setName && (
          <span className="ml-2 font-normal text-muted">
            Field set: {setName}
          </span>
        )}
      </h3>
      <CustomFieldsView fields={fields} values={values} showEmpty />
    </section>
  );
}

/** Values stored in an old version, for any field that still exists. */
function VersionFieldValues({ values }: { values: Record<string, unknown> }) {
  const { data: all = [] } = useCustomFields();
  const fields = all
    .filter((f) => f.entity === "case")
    .sort((a, b) => a.position - b.position);
  if (!Object.keys(values ?? {}).length) return null;
  return (
    <section>
      <h4 className="mb-1.5 text-sm font-semibold">Additional fields</h4>
      <CustomFieldsView fields={fields} values={values} />
    </section>
  );
}
