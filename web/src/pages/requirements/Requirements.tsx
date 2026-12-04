import { useMutation, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import {
  FileCheck2,
  Link2,
  MoreHorizontal,
  Pencil,
  Plus,
  Trash2,
  X,
} from "lucide-react";
import { useMemo, useState, type FormEvent } from "react";
import { Link, useParams, useSearchParams } from "react-router";

import { api, errorText } from "../../api/client";
import {
  keys,
  useMe,
  useRequirement,
  useRequirements,
  useStatusMap,
  useSuites,
} from "../../api/hooks";
import type { RequirementDetail, RequirementStatus } from "../../api/types";
import { RichTextEditor, RichTextView } from "../../components/RichText";
import { Comments } from "../../components/Comments";
import { Button } from "../../components/ui/Button";
import { Drawer } from "../../components/ui/Drawer";
import { EmptyState } from "../../components/ui/EmptyState";
import { Field, FormError } from "../../components/ui/Field";
import { Checkbox, Input } from "../../components/ui/Input";
import {
  MenuContent,
  MenuItem,
  MenuRoot,
  MenuTrigger,
} from "../../components/ui/Menu";
import { Modal } from "../../components/ui/Modal";
import { PageSpinner } from "../../components/ui/Spinner";
import { Table, TD, TH, THead, TR } from "../../components/ui/Table";
import { useToast } from "../../components/ui/Toast";
import { can } from "../../lib/perms";
import { PriorityBadge } from "../cases/Priority";
import { PageHeader } from "../PageHeader";
import { CasePicker } from "../runs/RunWizard";
import { StatusPill, TrendDots } from "../runs/Status";

const STATUS_LABELS: Record<RequirementStatus, string> = {
  not_tested: "Not tested",
  in_progress: "In progress",
  passed: "Passed",
  failed: "Failed",
  blocked: "Blocked",
};

/** Requirement status in the org's result-status colours (Passed, Failed, Blocked), with its name. */
export function RequirementStatusBadge({
  status,
  caseCount,
}: {
  status: RequirementStatus;
  caseCount?: number;
}) {
  const { list } = useStatusMap();
  const colour = list.find((s) => s.system_key === status)?.color;
  const label = caseCount === 0 ? "No test cases" : STATUS_LABELS[status];
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full border border-border px-2 py-0.5 text-xs font-medium whitespace-nowrap">
      <span
        aria-hidden
        className={clsx(
          "size-2 rounded-full",
          !colour && "border border-muted",
          status === "in_progress" && "bg-muted",
        )}
        style={colour ? { backgroundColor: colour } : undefined}
      />
      {label}
    </span>
  );
}

const HELP_KEY = "testhub.requirements.help-dismissed";

export function RequirementsPage() {
  const { projectId = "" } = useParams();
  const { data: me } = useMe();
  const [params, setParams] = useSearchParams();
  const openId = params.get("requirement");
  const [q, setQ] = useState("");
  const [tags, setTags] = useState<string[]>([]);
  // Kept in the URL (?uncovered=1), so the dashboard's coverage link and a reload both work.
  const uncovered = params.get("uncovered") === "1";
  const setUncovered = (on: boolean) =>
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        if (on) next.set("uncovered", "1");
        else next.delete("uncovered");
        return next;
      },
      { replace: true },
    );
  const [creating, setCreating] = useState(false);
  const [helpHidden, setHelpHidden] = useState(
    () => localStorage.getItem(HELP_KEY) === "1",
  );
  const list = useRequirements(projectId, {
    q: q.trim() || undefined,
    tags,
    uncovered,
  });
  const all = useRequirements(projectId);
  const allTags = useMemo(() => {
    const seen = new Map<string, string>();
    for (const r of all.data ?? [])
      for (const t of r.tags)
        if (!seen.has(t.toLowerCase())) seen.set(t.toLowerCase(), t);
    return [...seen.values()].sort((a, b) => a.localeCompare(b));
  }, [all.data]);

  if (!me) return null;
  const project = me.projects.find((p) => p.id === projectId);
  const canEdit = can(me, projectId, "requirement.edit");
  const open = (id: string | null) =>
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        if (id) next.set("requirement", id);
        else next.delete("requirement");
        return next;
      },
      { replace: true },
    );
  const toggleTag = (t: string) =>
    setTags((prev) =>
      prev.some((x) => x.toLowerCase() === t.toLowerCase())
        ? prev.filter((x) => x.toLowerCase() !== t.toLowerCase())
        : [...prev, t],
    );

  return (
    <div>
      <PageHeader
        crumbs={[
          { label: project?.name ?? "Project", to: `/projects/${projectId}` },
          { label: "Requirements" },
        ]}
        title="Requirements"
        actions={
          canEdit && (
            <Button onClick={() => setCreating(true)}>
              <Plus className="size-4" /> New requirement
            </Button>
          )
        }
      />
      {!helpHidden && (
        <div className="mb-4 flex items-start gap-3 rounded-lg border border-border bg-brand-soft/40 px-4 py-3 text-sm">
          <FileCheck2 className="mt-0.5 size-4 shrink-0 text-brand" />
          <p className="flex-1">
            A requirement is something the product must do, such as “Users can
            reset their password”. Link the test cases that check it, and its
            status follows their latest results: <strong>Failed</strong> if any
            case failed, <strong>Passed</strong> when all passed. A test case
            can also link itself: put the requirement's key (like{" "}
            {project?.key ?? "MM"}-Q1) or External ID in the case's{" "}
            <em>References</em>.
          </p>
          <button
            type="button"
            aria-label="Hide this help"
            className="rounded p-1 text-muted hover:bg-surface-2 hover:text-fg"
            onClick={() => {
              localStorage.setItem(HELP_KEY, "1");
              setHelpHidden(true);
            }}
          >
            <X className="size-4" />
          </button>
        </div>
      )}
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <Input
          aria-label="Search requirements"
          placeholder="Search name, description, key or External ID"
          className="w-80"
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
        {allTags.length > 0 && (
          <div
            className="flex flex-wrap items-center gap-1.5"
            role="group"
            aria-label="Filter by tag"
          >
            {allTags.map((t) => {
              const on = tags.some((x) => x.toLowerCase() === t.toLowerCase());
              return (
                <button
                  key={t}
                  type="button"
                  aria-pressed={on}
                  onClick={() => toggleTag(t)}
                  className={clsx(
                    "rounded-full border px-2.5 py-0.5 text-xs font-medium",
                    on
                      ? "border-transparent bg-brand text-white"
                      : "border-border text-muted hover:text-fg",
                  )}
                >
                  {t}
                </button>
              );
            })}
          </div>
        )}
        <label className="ml-auto flex items-center gap-1.5 text-sm whitespace-nowrap">
          <Checkbox
            checked={uncovered}
            onChange={(e) => setUncovered(e.target.checked)}
          />
          Only without test cases
        </label>
      </div>

      {list.isPending ? (
        <PageSpinner />
      ) : !list.data?.length ? (
        <EmptyState
          icon={FileCheck2}
          title={
            q.trim() || tags.length || uncovered
              ? "No requirements match"
              : "No requirements yet"
          }
          text={
            uncovered && !q.trim() && !tags.length
              ? "Every requirement has at least one test case."
              : q.trim() || tags.length
                ? "Try another search or tag."
                : "Add the requirements this project must meet, then link the test cases that check them."
          }
          action={
            canEdit &&
            !q.trim() &&
            !tags.length &&
            !uncovered && (
              <Button onClick={() => setCreating(true)}>
                <Plus className="size-4" /> New requirement
              </Button>
            )
          }
        />
      ) : (
        <Table>
          <THead>
            <tr>
              <TH className="w-24">Key</TH>
              <TH>Name</TH>
              <TH className="w-36">Status</TH>
              <TH className="w-24 text-right">Test cases</TH>
              <TH className="w-36">External ID</TH>
            </tr>
          </THead>
          <tbody>
            {list.data.map((r) => (
              <TR
                key={r.id}
                className={clsx(
                  "cursor-pointer hover:bg-surface-2",
                  openId === r.id && "bg-brand-soft/40",
                )}
                onClick={() => open(r.id)}
              >
                <TD className="font-medium whitespace-nowrap text-muted">
                  {r.key}
                </TD>
                <TD>
                  <button
                    type="button"
                    className="text-left font-medium hover:underline"
                    onClick={(e) => {
                      e.stopPropagation();
                      open(r.id);
                    }}
                  >
                    {r.name}
                  </button>
                  {r.tags.length > 0 && (
                    <div className="mt-1 flex flex-wrap gap-1">
                      {r.tags.map((t) => (
                        <span
                          key={t}
                          className="rounded-full bg-surface-2 px-2 py-0.5 text-xs text-muted"
                        >
                          {t}
                        </span>
                      ))}
                    </div>
                  )}
                </TD>
                <TD>
                  <RequirementStatusBadge
                    status={r.status}
                    caseCount={r.case_count}
                  />
                </TD>
                <TD className="text-right tabular-nums">{r.case_count}</TD>
                <TD className="text-sm">
                  {r.external_id ?? <span className="text-muted">—</span>}
                </TD>
              </TR>
            ))}
          </tbody>
        </Table>
      )}

      {openId && (
        <RequirementPanel
          projectId={projectId}
          requirementId={openId}
          canEdit={canEdit}
          canDelete={can(me, projectId, "requirement.delete")}
          onClose={() => open(null)}
        />
      )}
      {creating && (
        <RequirementFormModal
          projectId={projectId}
          onClose={() => setCreating(false)}
          onSaved={(r) => {
            setCreating(false);
            open(r.id);
          }}
        />
      )}
    </div>
  );
}

function RequirementFormModal({
  projectId,
  requirement,
  onClose,
  onSaved,
}: {
  projectId: string;
  requirement?: RequirementDetail;
  onClose: () => void;
  onSaved: (r: RequirementDetail) => void;
}) {
  const [name, setName] = useState(requirement?.name ?? "");
  const [description, setDescription] = useState(
    requirement?.description ?? "",
  );
  const [externalId, setExternalId] = useState(requirement?.external_id ?? "");
  const [tagText, setTagText] = useState(requirement?.tags.join(", ") ?? "");
  const queryClient = useQueryClient();
  const toast = useToast();
  const save = useMutation({
    mutationFn: () => {
      const body = {
        name,
        description,
        external_id: externalId,
        tags: tagText
          .split(",")
          .map((t) => t.trim())
          .filter(Boolean),
      };
      return requirement
        ? api<RequirementDetail>(`/requirements/${requirement.id}`, {
            method: "PATCH",
            body,
          })
        : api<RequirementDetail>(`/projects/${projectId}/requirements`, {
            method: "POST",
            body,
          });
    },
    onSuccess: (saved) => {
      queryClient.invalidateQueries({ queryKey: keys.requirements(projectId) });
      queryClient.setQueryData(keys.requirement(saved.id), saved);
      toast(requirement ? `${saved.key} saved` : `${saved.key} created`);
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
      onOpenChange={(o) => !o && onClose()}
      title={requirement ? `Edit ${requirement.key}` : "New requirement"}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button
            type="submit"
            form="requirement-form"
            loading={save.isPending}
            disabled={!name.trim()}
          >
            {requirement ? "Save" : "Create requirement"}
          </Button>
        </>
      }
    >
      <form id="requirement-form" className="space-y-4" onSubmit={submit}>
        <FormError message={save.error ? errorText(save.error) : null} />
        <Field label="Name" htmlFor="req-name">
          <Input
            id="req-name"
            autoFocus
            required
            maxLength={200}
            placeholder="e.g. Users can reset their password"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        </Field>
        <Field label="Description" htmlFor="req-description">
          <RichTextEditor
            compact
            label="Description"
            projectId={projectId}
            allowImages={false}
            value={description}
            onChange={setDescription}
          />
        </Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field
            label="External ID"
            htmlFor="req-external"
            hint="Optional. Its ID elsewhere, such as an Azure DevOps work item. Unique in the project."
          >
            <Input
              id="req-external"
              maxLength={200}
              value={externalId}
              onChange={(e) => setExternalId(e.target.value)}
            />
          </Field>
          <Field
            label="Tags"
            htmlFor="req-tags"
            hint="Separate with commas, e.g. Auth, Release 2.4"
          >
            <Input
              id="req-tags"
              value={tagText}
              onChange={(e) => setTagText(e.target.value)}
            />
          </Field>
        </div>
      </form>
    </Modal>
  );
}

function RequirementPanel({
  projectId,
  requirementId,
  canEdit,
  canDelete,
  onClose,
}: {
  projectId: string;
  requirementId: string;
  canEdit: boolean;
  canDelete: boolean;
  onClose: () => void;
}) {
  const { data: r, isPending, error } = useRequirement(requirementId);
  const { byId } = useStatusMap();
  const [dialog, setDialog] = useState<"edit" | "link" | "delete" | null>(null);
  const queryClient = useQueryClient();
  const toast = useToast();
  const remove = useMutation({
    mutationFn: () =>
      api(`/requirements/${requirementId}`, { method: "DELETE" }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: keys.requirements(projectId) });
      toast(`${r?.key} deleted`);
      onClose();
    },
  });

  return (
    <Drawer
      open
      wide
      onOpenChange={(o) => !o && onClose()}
      title={r ? `${r.key} ${r.name}` : "Requirement"}
    >
      {isPending ? (
        <PageSpinner />
      ) : !r ? (
        <p className="text-sm text-danger">
          {error ? errorText(error) : "Requirement not found"}
        </p>
      ) : (
        <div className="space-y-5">
          <div className="flex flex-wrap items-center gap-2">
            <RequirementStatusBadge
              status={r.status}
              caseCount={r.case_count}
            />
            {r.external_id && (
              <span className="text-xs text-muted">
                External ID {r.external_id}
              </span>
            )}
            {r.tags.map((t) => (
              <span
                key={t}
                className="rounded-full bg-surface-2 px-2 py-0.5 text-xs text-muted"
              >
                {t}
              </span>
            ))}
            <span className="flex-1" />
            {canEdit && (
              <>
                <Button size="sm" onClick={() => setDialog("link")}>
                  <Link2 className="size-4" /> Link test cases
                </Button>
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={() => setDialog("edit")}
                >
                  <Pencil className="size-4" /> Edit
                </Button>
              </>
            )}
            {canDelete && (
              <MenuRoot>
                <MenuTrigger asChild>
                  <Button
                    size="sm"
                    variant="secondary"
                    aria-label="More actions"
                  >
                    <MoreHorizontal className="size-4" />
                  </Button>
                </MenuTrigger>
                <MenuContent>
                  <MenuItem danger onSelect={() => setDialog("delete")}>
                    <Trash2 className="size-4" /> Delete requirement
                  </MenuItem>
                </MenuContent>
              </MenuRoot>
            )}
          </div>
          <section>
            <h3 className="mb-1 text-sm font-semibold">Description</h3>
            {r.description ? (
              <RichTextView html={r.description} />
            ) : (
              <p className="text-sm text-muted">No description.</p>
            )}
          </section>
          <section>
            <h3 className="mb-2 text-sm font-semibold">
              Test cases ({r.cases.length})
            </h3>
            {r.cases.length ? (
              <Table>
                <THead>
                  <tr>
                    <TH className="w-20">Key</TH>
                    <TH>Title</TH>
                    <TH className="w-24">Priority</TH>
                    <TH className="w-28">Latest</TH>
                    <TH className="w-24">Trend</TH>
                  </tr>
                </THead>
                <tbody>
                  {r.cases.map((c) => (
                    <TR key={c.id}>
                      <TD className="text-muted">{c.key}</TD>
                      <TD>
                        <Link
                          to={`/projects/${projectId}/cases?case=${c.id}`}
                          className="hover:underline"
                        >
                          {c.title}
                        </Link>
                        {c.via === "reference" && (
                          <p className="text-xs text-muted">
                            Linked through the case's References
                          </p>
                        )}
                      </TD>
                      <TD>
                        <PriorityBadge priority={c.priority} />
                      </TD>
                      <TD>
                        {c.status_id ? (
                          <StatusPill status={byId.get(c.status_id)} />
                        ) : (
                          <span className="text-xs text-muted">No results</span>
                        )}
                      </TD>
                      <TD>
                        <TrendDots trend={c.trend} byId={byId} />
                      </TD>
                    </TR>
                  ))}
                </tbody>
              </Table>
            ) : (
              <p className="text-sm text-muted">No test cases linked yet.</p>
            )}
          </section>
          <section>
            <h3 className="mb-2 text-sm font-semibold">Comments</h3>
            <Comments
              projectId={projectId}
              ownerType="requirement"
              ownerId={r.id}
            />
          </section>
        </div>
      )}
      {r && dialog === "edit" && (
        <RequirementFormModal
          projectId={projectId}
          requirement={r}
          onClose={() => setDialog(null)}
          onSaved={() => setDialog(null)}
        />
      )}
      {r && dialog === "link" && (
        <LinkCasesModal
          projectId={projectId}
          requirement={r}
          onClose={() => setDialog(null)}
        />
      )}
      <Modal
        open={dialog === "delete"}
        onOpenChange={(o) => !o && setDialog(null)}
        title={`Delete ${r?.key}?`}
        description="Its test cases are kept; only the links go."
        footer={
          <>
            <Button variant="secondary" onClick={() => setDialog(null)}>
              Cancel
            </Button>
            <Button
              variant="danger"
              loading={remove.isPending}
              onClick={() => remove.mutate()}
            >
              Delete requirement
            </Button>
          </>
        }
      >
        <p className="text-sm">“{r?.name}”</p>
      </Modal>
    </Drawer>
  );
}

function LinkCasesModal({
  projectId,
  requirement,
  onClose,
}: {
  projectId: string;
  requirement: RequirementDetail;
  onClose: () => void;
}) {
  const { data: suites = [] } = useSuites(projectId);
  const [chosen, setChosen] = useState<string[]>(
    requirement.cases.filter((c) => c.via === "link").map((c) => c.id),
  );
  const byRef = requirement.cases.filter((c) => c.via === "reference").length;
  const queryClient = useQueryClient();
  const toast = useToast();
  const save = useMutation({
    mutationFn: () =>
      api<RequirementDetail>(`/requirements/${requirement.id}/cases`, {
        method: "PUT",
        body: { case_ids: chosen },
      }),
    onSuccess: (saved) => {
      queryClient.setQueryData(keys.requirement(saved.id), saved);
      queryClient.invalidateQueries({ queryKey: keys.requirements(projectId) });
      toast(`${saved.key} now has ${saved.case_count} test cases`);
      onClose();
    },
  });
  return (
    <Modal
      open
      wide
      onOpenChange={(o) => !o && onClose()}
      title={`Test cases for ${requirement.key}`}
      description={
        byRef
          ? `${byRef} more case${byRef === 1 ? " is" : "s are"} linked through their References and stay linked.`
          : "Pick the test cases that check this requirement."
      }
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button loading={save.isPending} onClick={() => save.mutate()}>
            Save ({chosen.length} chosen)
          </Button>
        </>
      }
    >
      <FormError message={save.error ? errorText(save.error) : null} />
      <CasePicker
        projectId={projectId}
        suites={suites}
        value={chosen}
        onChange={setChosen}
      />
    </Modal>
  );
}
