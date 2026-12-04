import { useMutation, useQueryClient } from "@tanstack/react-query";
import { FolderKanban, Plus } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link } from "react-router";

import { api, errorText } from "../../api/client";
import { keys, usePlans, useStatusMap } from "../../api/hooks";
import type { Plan, PlanDetail } from "../../api/types";
import { Button } from "../../components/ui/Button";
import { EmptyState } from "../../components/ui/EmptyState";
import { Field, FormError } from "../../components/ui/Field";
import { Input, Textarea } from "../../components/ui/Input";
import { Modal } from "../../components/ui/Modal";
import { PageSpinner } from "../../components/ui/Spinner";
import { Table, TD, TH, THead, TR } from "../../components/ui/Table";
import { useToast } from "../../components/ui/Toast";
import { formatDate } from "../../lib/format";
import { StatusBar } from "../runs/Status";

export function PlansList({
  projectId,
  canEdit,
  onCreate,
}: {
  projectId: string;
  canEdit: boolean;
  onCreate: () => void;
}) {
  const plans = usePlans(projectId);
  const { byId } = useStatusMap();
  if (plans.isPending) return <PageSpinner />;
  if (!plans.data?.length)
    return (
      <EmptyState
        icon={FolderKanban}
        title="No test plans yet"
        text="A test plan groups the runs of one release or sprint, so you can follow them together."
        action={
          canEdit && (
            <Button onClick={onCreate}>
              <Plus className="size-4" /> New test plan
            </Button>
          )
        }
      />
    );
  return (
    <Table>
      <THead>
        <tr>
          <TH className="w-24">Key</TH>
          <TH>Name</TH>
          <TH className="w-64">Progress</TH>
          <TH className="w-28 text-right">Complete</TH>
          <TH className="w-28 text-right">Passed</TH>
          <TH className="w-20 text-right">Runs</TH>
        </tr>
      </THead>
      <tbody>
        {plans.data.map((plan) => (
          <TR key={plan.id} className="hover:bg-surface-2">
            <TD className="font-medium whitespace-nowrap text-muted">
              {plan.key}
            </TD>
            <TD>
              <Link
                to={`/projects/${projectId}/plans/${plan.id}`}
                className="font-medium hover:underline"
              >
                {plan.name}
              </Link>
              <p className="text-xs text-muted">
                {plan.total} case{plan.total === 1 ? "" : "s"} · created{" "}
                {formatDate(plan.created_at)}
                {plan.created_by_name ? ` by ${plan.created_by_name}` : ""}
                {plan.overdue_runs > 0 && (
                  <span className="text-danger">
                    {" "}
                    · {plan.overdue_runs} overdue run
                    {plan.overdue_runs === 1 ? "" : "s"}
                  </span>
                )}
              </p>
            </TD>
            <TD>
              <StatusBar run={plan} byId={byId} />
            </TD>
            <TD className="text-right font-semibold tabular-nums">
              {plan.percent_complete}%
            </TD>
            <TD className="text-right tabular-nums">{plan.percent_passed}%</TD>
            <TD className="text-right tabular-nums">{plan.run_count}</TD>
          </TR>
        ))}
      </tbody>
    </Table>
  );
}

/** Create a plan, or edit one (name and description). */
export function PlanFormModal({
  projectId,
  plan,
  onClose,
  onSaved,
}: {
  projectId: string;
  plan?: Plan;
  onClose: () => void;
  onSaved: (plan: PlanDetail) => void;
}) {
  const [name, setName] = useState(plan?.name ?? "");
  const [description, setDescription] = useState(plan?.description ?? "");
  const queryClient = useQueryClient();
  const toast = useToast();
  const save = useMutation({
    mutationFn: () =>
      plan
        ? api<PlanDetail>(`/plans/${plan.id}`, {
            method: "PATCH",
            body: { name, description },
          })
        : api<PlanDetail>(`/projects/${projectId}/plans`, {
            method: "POST",
            body: { name, description },
          }),
    onSuccess: (saved) => {
      queryClient.invalidateQueries({ queryKey: keys.plans(projectId) });
      queryClient.setQueryData(keys.plan(saved.id), saved);
      toast(plan ? `${saved.key} saved` : `${saved.key} created`);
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
      onOpenChange={(open) => !open && onClose()}
      title={plan ? `Edit ${plan.key}` : "New test plan"}
      description={
        plan
          ? undefined
          : "Group the runs of one release or sprint. You can add runs next."
      }
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button
            type="submit"
            form="plan-form"
            loading={save.isPending}
            disabled={!name.trim()}
          >
            {plan ? "Save" : "Create test plan"}
          </Button>
        </>
      }
    >
      <form id="plan-form" className="space-y-4" onSubmit={submit}>
        <FormError message={save.error ? errorText(save.error) : null} />
        <Field label="Name" htmlFor="plan-name">
          <Input
            id="plan-name"
            autoFocus
            required
            maxLength={200}
            placeholder="e.g. Release 2.4"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        </Field>
        <Field label="Description" htmlFor="plan-description">
          <Textarea
            id="plan-description"
            maxLength={5000}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
          />
        </Field>
      </form>
    </Modal>
  );
}
