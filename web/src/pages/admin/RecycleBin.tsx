import { useMutation, useQueryClient } from "@tanstack/react-query";
import { RotateCcw, Trash2 } from "lucide-react";
import { useState } from "react";

import { api, errorText } from "../../api/client";
import { keys, useProjects, useRecycleBin } from "../../api/hooks";
import type { BinItem, BinKind } from "../../api/types";
import { Button } from "../../components/ui/Button";
import { EmptyState } from "../../components/ui/EmptyState";
import { FormError } from "../../components/ui/Field";
import { Select } from "../../components/ui/Input";
import { Modal } from "../../components/ui/Modal";
import { PageSpinner } from "../../components/ui/Spinner";
import { Table, TD, TH, THead, TR } from "../../components/ui/Table";
import { useToast } from "../../components/ui/Toast";
import { formatDateTime, timeAgo } from "../../lib/format";
import { PageHeader } from "../PageHeader";

const KINDS: { value: BinKind; label: string }[] = [
  { value: "suite", label: "Suite" },
  { value: "section", label: "Section" },
  { value: "case", label: "Test case" },
  { value: "run", label: "Test run" },
  { value: "plan", label: "Test plan" },
  { value: "issue", label: "Issue" },
  { value: "requirement", label: "Requirement" },
];
const kindLabel = (k: BinKind) => KINDS.find((x) => x.value === k)?.label ?? k;

export function AdminRecycleBin() {
  const { data: items, isPending } = useRecycleBin();
  const { data: projects = [] } = useProjects();
  const [kind, setKind] = useState("");
  const [projectId, setProjectId] = useState("");
  const [purging, setPurging] = useState<BinItem | null>(null);
  const queryClient = useQueryClient();
  const toast = useToast();

  const refresh = () => {
    // Restored items reappear in their lists.
    queryClient.invalidateQueries({ queryKey: keys.recycleBin });
    queryClient.invalidateQueries({ queryKey: ["projects"] });
    queryClient.invalidateQueries({ queryKey: ["runs"] });
    queryClient.invalidateQueries({ queryKey: ["plans"] });
  };
  const restore = useMutation({
    mutationFn: (item: BinItem) =>
      api("/admin/recycle-bin/restore", {
        method: "POST",
        body: { kind: item.kind, id: item.id },
      }),
    onSuccess: (_, item) => {
      refresh();
      toast(`${item.name} restored`);
    },
    onError: (e) => toast(errorText(e), "error"),
  });
  const purge = useMutation({
    mutationFn: (item: BinItem) =>
      api(`/admin/recycle-bin/${item.kind}/${item.id}`, { method: "DELETE" }),
    onSuccess: (_, item) => {
      refresh();
      setPurging(null);
      toast(`${item.name} deleted for good`);
    },
  });

  if (isPending) return <PageSpinner />;
  const shown = (items ?? []).filter(
    (i) =>
      (!kind || i.kind === kind) && (!projectId || i.project_id === projectId),
  );

  return (
    <div className="max-w-6xl">
      <PageHeader
        title="Recycle bin"
        subtitle="Deleted items from every project. Restore them, or delete them for good. A suite or section comes back with the cases deleted together with it."
      />
      <div className="mb-4 flex flex-wrap gap-2">
        <Select
          aria-label="Kind of item"
          value={kind}
          onChange={(e) => setKind(e.target.value)}
          className="w-44"
        >
          <option value="">All kinds</option>
          {KINDS.map((k) => (
            <option key={k.value} value={k.value}>
              {k.label}
            </option>
          ))}
        </Select>
        <Select
          aria-label="Project"
          value={projectId}
          onChange={(e) => setProjectId(e.target.value)}
          className="w-56"
        >
          <option value="">All projects</option>
          {projects.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </Select>
      </div>
      {!shown.length ? (
        <EmptyState
          icon={Trash2}
          title={items?.length ? "Nothing matches" : "The recycle bin is empty"}
          text="Deleted suites, sections, test cases, runs, plans, issues and requirements show up here."
        />
      ) : (
        <Table>
          <THead>
            <tr>
              <TH className="w-28">Kind</TH>
              <TH>Item</TH>
              <TH className="w-44">Project</TH>
              <TH className="w-48">Deleted</TH>
              <TH className="w-56">
                <span className="sr-only">Actions</span>
              </TH>
            </tr>
          </THead>
          <tbody>
            {shown.map((i) => (
              <TR key={`${i.kind}-${i.id}`}>
                <TD className="text-muted">{kindLabel(i.kind)}</TD>
                <TD>
                  <span className="font-medium">{i.name}</span>
                  {i.detail && (
                    <span className="block text-xs text-muted">{i.detail}</span>
                  )}
                </TD>
                <TD>{i.project_name}</TD>
                <TD>
                  <span title={formatDateTime(i.deleted_at)}>
                    {timeAgo(i.deleted_at)}
                  </span>
                  {i.deleted_by_name && (
                    <span className="block text-xs text-muted">
                      by {i.deleted_by_name}
                    </span>
                  )}
                </TD>
                <TD>
                  <div className="flex justify-end gap-2">
                    <Button
                      size="sm"
                      variant="secondary"
                      loading={
                        restore.isPending && restore.variables?.id === i.id
                      }
                      onClick={() => restore.mutate(i)}
                    >
                      <RotateCcw className="size-4" /> Restore
                    </Button>
                    <Button
                      size="sm"
                      variant="secondary"
                      onClick={() => {
                        purge.reset();
                        setPurging(i);
                      }}
                    >
                      Delete for good
                    </Button>
                  </div>
                </TD>
              </TR>
            ))}
          </tbody>
        </Table>
      )}
      <Modal
        open={!!purging}
        onOpenChange={(o) => !o && setPurging(null)}
        title={`Delete ${purging?.name} for good?`}
        description="This can't be undone."
        footer={
          <>
            <Button variant="secondary" onClick={() => setPurging(null)}>
              Cancel
            </Button>
            <Button
              variant="danger"
              loading={purge.isPending}
              onClick={() => purging && purge.mutate(purging)}
            >
              Delete for good
            </Button>
          </>
        }
      >
        <FormError message={purge.error ? errorText(purge.error) : null} />
        <p className="text-sm">
          {purging?.kind === "run"
            ? "The run, its results, comments and attached files are removed."
            : purging?.kind === "suite" ||
                purging?.kind === "section" ||
                purging?.kind === "case"
              ? "The test cases, their history, comments and files are removed. Test cases used in a run can't be deleted for good: the run keeps them."
              : "It is removed with its comments and history."}
        </p>
      </Modal>
    </div>
  );
}
