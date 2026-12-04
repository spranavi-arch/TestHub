import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  Copy,
  FolderKanban,
  ListPlus,
  MoreHorizontal,
  Pencil,
  Plus,
  Trash2,
} from "lucide-react";
import { useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router";

import { api, errorText } from "../../api/client";
import { keys, useMe, usePlan, useRuns, useStatusMap } from "../../api/hooks";
import type { PlanDetail, Run } from "../../api/types";
import { Button } from "../../components/ui/Button";
import { EmptyState } from "../../components/ui/EmptyState";
import { FormError } from "../../components/ui/Field";
import { Checkbox, Input } from "../../components/ui/Input";
import {
  MenuContent,
  MenuItem,
  MenuRoot,
  MenuSeparator,
  MenuTrigger,
} from "../../components/ui/Menu";
import { Modal } from "../../components/ui/Modal";
import { PageSpinner } from "../../components/ui/Spinner";
import { useToast } from "../../components/ui/Toast";
import { can } from "../../lib/perms";
import { PageHeader } from "../PageHeader";
import { RunWizard } from "../runs/RunWizard";
import { StatusBar, StatusCounts } from "../runs/Status";
import { RunsTable } from "../runs/TestRuns";
import { PlanFormModal } from "./Plans";

const MAX_RUNS = 50;

export function PlanPage() {
  const { projectId = "", planId = "" } = useParams();
  const { data: me } = useMe();
  const planQuery = usePlan(planId);
  const plan = planQuery.data;
  const { byId } = useStatusMap();
  const [dialog, setDialog] = useState<
    "edit" | "add" | "delete" | "newRun" | null
  >(null);
  const queryClient = useQueryClient();
  const toast = useToast();
  const navigate = useNavigate();

  const refresh = (saved?: PlanDetail) => {
    if (saved) queryClient.setQueryData(keys.plan(saved.id), saved);
    else queryClient.invalidateQueries({ queryKey: keys.plan(planId) });
    queryClient.invalidateQueries({ queryKey: keys.plans(projectId) });
    queryClient.invalidateQueries({ queryKey: keys.runs(projectId) });
  };
  const changeRuns = useMutation({
    mutationFn: (body: { add?: string[]; remove?: string[] }) =>
      api<PlanDetail>(`/plans/${planId}/runs`, { method: "POST", body }),
    onSuccess: (saved) => refresh(saved),
    onError: (e) => toast(errorText(e), "error"),
  });
  const duplicate = useMutation({
    mutationFn: () =>
      api<PlanDetail>(`/plans/${planId}/duplicate`, { method: "POST" }),
    onSuccess: (copy) => {
      refresh();
      const skipped = copy.skipped_runs?.length
        ? ` (${copy.skipped_runs.length} run${copy.skipped_runs.length === 1 ? "" : "s"} skipped: no matching test cases)`
        : "";
      toast(`${copy.key} created with ${copy.run_count} runs${skipped}`);
      navigate(`/projects/${projectId}/plans/${copy.id}`);
    },
    onError: (e) => toast(errorText(e), "error"),
  });
  const remove = useMutation({
    mutationFn: () => api(`/plans/${planId}`, { method: "DELETE" }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: keys.plans(projectId) });
      queryClient.invalidateQueries({ queryKey: keys.runs(projectId) });
      toast(`${plan?.key} deleted; its runs are kept`);
      navigate(`/projects/${projectId}/plans`);
    },
  });

  if (!me || planQuery.isPending) return <PageSpinner />;
  if (!plan)
    return (
      <EmptyState
        icon={FolderKanban}
        title="Test plan not found"
        text="It may have been deleted, or you don't have access to it."
      />
    );
  const project = me.projects.find((p) => p.id === projectId);
  const canEdit = can(me, projectId, "test_run.edit");
  const canDelete = can(me, projectId, "test_run.delete");
  const full = plan.run_count >= MAX_RUNS;

  return (
    <div>
      <PageHeader
        crumbs={[
          { label: project?.name ?? "Project", to: `/projects/${projectId}` },
          { label: "Test plans", to: `/projects/${projectId}/plans` },
          { label: plan.key },
        ]}
        title={
          <>
            <span className="text-muted">{plan.key}</span> {plan.name}
          </>
        }
        subtitle={plan.description || undefined}
        actions={
          <>
            {canEdit && (
              <>
                <Button
                  variant="secondary"
                  disabled={full}
                  title={full ? `A plan can hold ${MAX_RUNS} runs` : undefined}
                  onClick={() => setDialog("add")}
                >
                  <ListPlus className="size-4" /> Add runs
                </Button>
                <Button
                  disabled={full}
                  title={full ? `A plan can hold ${MAX_RUNS} runs` : undefined}
                  onClick={() => setDialog("newRun")}
                >
                  <Plus className="size-4" /> New run in plan
                </Button>
              </>
            )}
            {(canEdit || canDelete) && (
              <MenuRoot>
                <MenuTrigger asChild>
                  <Button variant="secondary" aria-label="More actions">
                    <MoreHorizontal className="size-4" />
                  </Button>
                </MenuTrigger>
                <MenuContent>
                  {canEdit && (
                    <>
                      <MenuItem onSelect={() => setDialog("edit")}>
                        <Pencil className="size-4" /> Edit name and description
                      </MenuItem>
                      <MenuItem
                        disabled={!plan.run_count || duplicate.isPending}
                        onSelect={() => duplicate.mutate()}
                      >
                        <Copy className="size-4" /> Duplicate for the next cycle
                      </MenuItem>
                    </>
                  )}
                  {canEdit && canDelete && <MenuSeparator />}
                  {canDelete && (
                    <MenuItem danger onSelect={() => setDialog("delete")}>
                      <Trash2 className="size-4" /> Delete test plan
                    </MenuItem>
                  )}
                </MenuContent>
              </MenuRoot>
            )}
          </>
        }
      />

      <dl className="mb-4 grid grid-cols-2 gap-3 sm:grid-cols-5">
        <Tile label="Test runs" value={`${plan.run_count}`} />
        <Tile label="Test cases" value={`${plan.total}`} />
        <Tile
          label="Complete"
          value={`${plan.percent_complete}%`}
          sub={`${plan.completed} of ${plan.total}`}
        />
        <Tile
          label="Passed"
          value={`${plan.percent_passed}%`}
          sub={`${plan.passed} of ${plan.total}`}
        />
        <Tile
          label="Overdue runs"
          value={`${plan.overdue_runs}`}
          sub="Deadline passed, not complete"
          alert={plan.overdue_runs > 0}
        />
      </dl>
      {plan.total > 0 && (
        <div className="mb-6 space-y-2 rounded-lg border border-border bg-surface p-4">
          <StatusBar run={plan} byId={byId} className="h-3" />
          <StatusCounts run={plan} byId={byId} />
        </div>
      )}

      {plan.runs.length ? (
        <RunsTable
          projectId={projectId}
          runs={plan.runs}
          byId={byId}
          showPlan={false}
          onRemove={
            canEdit
              ? (run) => changeRuns.mutate({ remove: [run.id] })
              : undefined
          }
        />
      ) : (
        <EmptyState
          icon={FolderKanban}
          title="No runs in this plan yet"
          text={
            canEdit
              ? "Add existing runs, or create a new run straight into this plan."
              : "Runs added to this plan will appear here."
          }
        />
      )}

      {dialog === "edit" && (
        <PlanFormModal
          projectId={projectId}
          plan={plan}
          onClose={() => setDialog(null)}
          onSaved={(saved) => {
            refresh(saved);
            setDialog(null);
          }}
        />
      )}
      {dialog === "add" && (
        <AddRunsModal
          projectId={projectId}
          plan={plan}
          onClose={() => setDialog(null)}
          onAdd={(ids) =>
            changeRuns.mutate(
              { add: ids },
              { onSuccess: () => setDialog(null) },
            )
          }
          saving={changeRuns.isPending}
          error={changeRuns.error ? errorText(changeRuns.error) : null}
        />
      )}
      {dialog === "newRun" && (
        <RunWizard
          projectId={projectId}
          mode={{ kind: "create", planId: plan.id }}
          onClose={() => setDialog(null)}
          onSaved={() => {
            refresh();
            setDialog(null);
          }}
        />
      )}
      <Modal
        open={dialog === "delete"}
        onOpenChange={(open) => !open && setDialog(null)}
        title={`Delete ${plan.key}?`}
        description="Its runs and their results are kept; they just won't belong to a plan any more."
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
              Delete test plan
            </Button>
          </>
        }
      >
        <FormError message={remove.error ? errorText(remove.error) : null} />
        <p className="text-sm">
          “{plan.name}” has {plan.run_count} run
          {plan.run_count === 1 ? "" : "s"}.
        </p>
      </Modal>
    </div>
  );
}

function Tile({
  label,
  value,
  sub,
  alert,
}: {
  label: string;
  value: string;
  sub?: string;
  alert?: boolean;
}) {
  return (
    <div className="rounded-lg border border-border bg-surface px-4 py-3">
      <dt className="text-xs text-muted">{label}</dt>
      <dd
        className={
          alert
            ? "text-2xl font-semibold text-danger tabular-nums"
            : "text-2xl font-semibold tabular-nums"
        }
      >
        {value}
      </dd>
      {sub && <dd className="text-xs text-muted">{sub}</dd>}
    </div>
  );
}

function AddRunsModal({
  projectId,
  plan,
  onClose,
  onAdd,
  saving,
  error,
}: {
  projectId: string;
  plan: PlanDetail;
  onClose: () => void;
  onAdd: (ids: string[]) => void;
  saving: boolean;
  error: string | null;
}) {
  const runs = useRuns(projectId);
  const [q, setQ] = useState("");
  const [unplannedOnly, setUnplannedOnly] = useState(true);
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const room = MAX_RUNS - plan.run_count;

  const shown = useMemo(() => {
    const term = q.trim().toLowerCase();
    return (runs.data ?? []).filter(
      (r: Run) =>
        r.plan_id !== plan.id &&
        (!unplannedOnly || !r.plan_id) &&
        (!term ||
          r.name.toLowerCase().includes(term) ||
          r.key.toLowerCase().includes(term)),
    );
  }, [runs.data, q, unplannedOnly, plan.id]);

  const toggle = (id: string) =>
    setChosen((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  return (
    <Modal
      open
      wide
      onOpenChange={(open) => !open && onClose()}
      title={`Add runs to ${plan.key}`}
      description={`A plan holds up to ${MAX_RUNS} runs; this one has room for ${room} more.`}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button
            loading={saving}
            disabled={!chosen.size || chosen.size > room}
            onClick={() => onAdd([...chosen])}
          >
            Add {chosen.size || ""} run{chosen.size === 1 ? "" : "s"}
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <FormError
          message={
            error ??
            (chosen.size > room
              ? `Choose at most ${room} run${room === 1 ? "" : "s"}.`
              : null)
          }
        />
        <div className="flex flex-wrap items-center gap-3">
          <Input
            aria-label="Search runs"
            placeholder="Search by name or key"
            className="max-w-xs"
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
          <label className="flex items-center gap-2 text-sm">
            <Checkbox
              checked={unplannedOnly}
              onChange={(e) => setUnplannedOnly(e.target.checked)}
            />
            Only runs not in a plan
          </label>
        </div>
        {runs.isPending ? (
          <PageSpinner />
        ) : !shown.length ? (
          <p className="py-6 text-center text-sm text-muted">No runs to add.</p>
        ) : (
          <ul className="max-h-96 divide-y divide-border overflow-y-auto rounded-md border border-border">
            {shown.map((r) => (
              <li key={r.id}>
                <label className="flex cursor-pointer items-center gap-3 px-3 py-2 hover:bg-surface-2">
                  <Checkbox
                    checked={chosen.has(r.id)}
                    disabled={!!r.plan_id}
                    onChange={() => toggle(r.id)}
                    aria-label={`${r.key} ${r.name}`}
                  />
                  <span className="w-16 text-sm text-muted">{r.key}</span>
                  <span className="flex-1 text-sm font-medium">{r.name}</span>
                  {r.plan_key && (
                    <span
                      className="text-xs text-muted"
                      title="Moving it isn't possible: remove it from that plan first"
                    >
                      in {r.plan_key}
                    </span>
                  )}
                  <span className="w-12 text-right text-xs text-muted tabular-nums">
                    {r.percent_complete}%
                  </span>
                </label>
              </li>
            ))}
          </ul>
        )}
      </div>
    </Modal>
  );
}
