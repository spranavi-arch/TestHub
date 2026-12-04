import {
  closestCenter,
  DndContext,
  KeyboardSensor,
  PointerSensor,
  useSensor,
  useSensors,
  type DragEndEvent,
} from "@dnd-kit/core";
import {
  arrayMove,
  SortableContext,
  sortableKeyboardCoordinates,
  useSortable,
  verticalListSortingStrategy,
} from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import {
  Bot,
  FileDown,
  FileUp,
  FolderInput,
  GripVertical,
  ListChecks,
  Plus,
  Search,
  Trash2,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { useParams, useSearchParams } from "react-router";

import { api, errorText } from "../../api/client";
import {
  caseQueryString,
  keys,
  useCase,
  useCases,
  useCaseTypes,
  useCustomFields,
  useMe,
  useStatusMap,
  useSuites,
} from "../../api/hooks";
import type { CasePage, CaseSummary, Priority } from "../../api/types";
import { Button } from "../../components/ui/Button";
import { Checkbox, Input, Select } from "../../components/ui/Input";
import { EmptyState } from "../../components/ui/EmptyState";
import { Modal } from "../../components/ui/Modal";
import { PageSpinner, Spinner } from "../../components/ui/Spinner";
import { useToast } from "../../components/ui/Toast";
import { formatMinutes } from "../../lib/format";
import { can } from "../../lib/perms";
import { CaseDetailPane } from "./CaseDetailPane";
import { CaseEditor } from "./CaseEditor";
import { ImportModal } from "./ImportModal";
import { TrendDots } from "../runs/Status";
import { PRIORITIES, PriorityBadge } from "./Priority";
import { SuiteTree, type Scope } from "./SuiteTree";

export function TestCases() {
  const { projectId = "" } = useParams();
  const { data: me } = useMe();
  const [params, setParams] = useSearchParams();
  const scope: Scope = {
    suiteId: params.get("suite") ?? undefined,
    sectionId: params.get("section") ?? undefined,
  };
  const selectedId = params.get("case");
  const [search, setSearch] = useState(params.get("q") ?? "");
  const [priority, setPriority] = useState<Priority | "">("");
  const [typeId, setTypeId] = useState("");
  const [automated, setAutomated] = useState<"" | "yes" | "no">("");
  const [fieldFilter, setFieldFilter] = useState("");
  const { data: everyField = [] } = useCustomFields();
  // Fields people filter by: ones with a fixed set of values, in any field set.
  const filterFields = everyField
    .filter(
      (f) =>
        f.entity === "case" &&
        f.is_active &&
        (f.project_ids === null || f.project_ids.includes(projectId)) &&
        ["dropdown", "multiselect", "checkbox"].includes(f.type),
    )
    .sort((a, b) => a.position - b.position);
  const [checked, setChecked] = useState<Set<string>>(new Set());
  const [editor, setEditor] = useState<
    | { kind: "create"; suiteId?: string; sectionId?: string }
    | { kind: "edit"; caseId: string }
    | null
  >(null);
  const [importing, setImporting] = useState(false);

  const canView = can(me, projectId, "test_case.view");
  const canEdit = can(me, projectId, "test_case.edit");
  const canDelete = can(me, projectId, "test_case.delete");
  const suitesQuery = useSuites(projectId);
  const suites = useMemo(() => suitesQuery.data ?? [], [suitesQuery.data]);
  const { data: types = [] } = useCaseTypes();

  // Debounce the search box into the URL.
  useEffect(() => {
    // Only write when the text changed: a no-op write right after load would
    // overwrite other params set meanwhile (e.g. a case opened within 250 ms).
    if (search.trim() === (params.get("q") ?? "")) return;
    const t = setTimeout(() => {
      written.current = search.trim();
      update({ q: search.trim() || null });
    }, 250);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [search]);
  // The URL changed some other way (sidebar link, back button): show what is really filtering.
  const written = useRef(params.get("q") ?? "");
  const urlQ = params.get("q") ?? "";
  useEffect(() => {
    if (urlQ === written.current) return;
    written.current = urlQ;
    setSearch(urlQ);
  }, [urlQ]);

  const query = {
    suite_id: scope.sectionId ? undefined : scope.suiteId,
    section_id: scope.sectionId,
    q: params.get("q") ?? undefined,
    priority: priority ? [priority] : undefined,
    type_id: typeId ? [typeId] : undefined,
    cf: fieldFilter ? [fieldFilter] : undefined,
    automated: automated ? automated === "yes" : undefined,
  };
  const casesQuery = useCases(projectId, query);
  const editingCase = useCase(editor?.kind === "edit" ? editor.caseId : null);

  function update(changes: Record<string, string | null>) {
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        for (const [k, v] of Object.entries(changes)) {
          if (v) next.set(k, v);
          else next.delete(k);
        }
        return next;
      },
      { replace: true },
    );
  }

  if (!me) return null;
  if (!canView) {
    return (
      <EmptyState
        icon={ListChecks}
        title="You can't see this project's test cases"
        text="Your role doesn't include Test Case › View. You'll still see cases assigned to you in test runs."
      />
    );
  }
  if (suitesQuery.isPending) return <PageSpinner />;

  const project = me.projects.find((p) => p.id === projectId);
  const items = casesQuery.data?.items ?? [];
  const filtered = !!(
    query.q ||
    priority ||
    typeId ||
    fieldFilter ||
    automated
  );
  const reorderable = canEdit && !!scope.sectionId && !filtered;
  const scopeSuite = scope.sectionId
    ? suites.find((s) => s.sections.some((x) => x.id === scope.sectionId))
    : undefined;
  const scopeLabel = scope.sectionId
    ? suites.flatMap((s) => s.sections).find((x) => x.id === scope.sectionId)
        ?.name
    : scope.suiteId
      ? suites.find((s) => s.id === scope.suiteId)?.name
      : "All test cases";

  return (
    // Full-height three-pane layout: cancel the page padding from AppShell's <main>.
    <div className="-mx-6 -my-6 flex h-[calc(100%+3rem)] min-h-0">
      <aside className="w-64 shrink-0 border-r border-border bg-surface">
        <SuiteTree
          projectId={projectId}
          suites={suites}
          scope={scope}
          onScope={(s) => {
            setChecked(new Set());
            update({ suite: s.suiteId ?? null, section: s.sectionId ?? null });
          }}
          canEdit={canEdit}
          canDelete={canDelete}
        />
      </aside>

      <section className="flex min-w-0 flex-1 flex-col">
        <div className="flex flex-wrap items-center gap-2 border-b border-border bg-surface px-4 py-3">
          <div className="mr-auto min-w-0">
            <p className="text-xs text-muted">
              {project?.name} · Test cases
              {scopeSuite ? ` › ${scopeSuite.name}` : ""}
            </p>
            <h1 className="truncate text-lg font-semibold">{scopeLabel}</h1>
          </div>
          <a
            href={`/api/v1/projects/${projectId}/cases/export.csv${caseQueryString(query)}`}
            download
            className="inline-flex h-10 items-center gap-2 rounded-md border border-border bg-surface px-4 text-sm text-fg hover:bg-surface-2"
          >
            <FileDown className="size-4" /> Export CSV
          </a>
          {canEdit && (
            <>
              <Button variant="secondary" onClick={() => setImporting(true)}>
                <FileUp className="size-4" /> Import CSV
              </Button>
              <Button
                onClick={() =>
                  setEditor({
                    kind: "create",
                    suiteId: scope.suiteId,
                    sectionId: scope.sectionId,
                  })
                }
              >
                <Plus className="size-4" /> New test case
              </Button>
            </>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2">
          <div className="relative w-64">
            <Search className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted" />
            <Input
              aria-label="Search test cases"
              className="h-9 pl-8"
              placeholder="Search title or key"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>
          <div className="w-36">
            <Select
              aria-label="Filter by priority"
              className="h-9"
              value={priority}
              onChange={(e) => setPriority(e.target.value as Priority | "")}
            >
              <option value="">Any priority</option>
              {PRIORITIES.map((p) => (
                <option key={p.value} value={p.value}>
                  {p.label}
                </option>
              ))}
            </Select>
          </div>
          <div className="w-40">
            <Select
              aria-label="Filter by type"
              className="h-9"
              value={typeId}
              onChange={(e) => setTypeId(e.target.value)}
            >
              <option value="">Any type</option>
              {types.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name}
                </option>
              ))}
            </Select>
          </div>
          <div className="w-40">
            <Select
              aria-label="Filter by automated"
              className="h-9"
              value={automated}
              onChange={(e) =>
                setAutomated(e.target.value as "" | "yes" | "no")
              }
            >
              <option value="">Any automation</option>
              <option value="yes">Automated</option>
              <option value="no">Manual</option>
            </Select>
          </div>
          {filterFields.length > 0 && (
            <div className="w-52">
              <Select
                aria-label="Filter by custom field"
                className="h-9"
                value={fieldFilter}
                onChange={(e) => setFieldFilter(e.target.value)}
              >
                <option value="">Any field value</option>
                {filterFields.map((f) => (
                  <optgroup key={f.id} label={f.name}>
                    {f.type === "checkbox" ? (
                      <>
                        <option value={`${f.id}:true`}>{f.name}: Yes</option>
                        <option value={`${f.id}:false`}>{f.name}: No</option>
                      </>
                    ) : (
                      (f.options.choices ?? []).map((c) => (
                        <option key={c.id} value={`${f.id}:${c.id}`}>
                          {f.name}: {c.label}
                        </option>
                      ))
                    )}
                  </optgroup>
                ))}
              </Select>
            </div>
          )}
          <span className="ml-auto text-xs text-muted">
            {casesQuery.isFetching ? (
              <Spinner className="size-3.5" />
            ) : (
              `${casesQuery.data?.total ?? 0} ${casesQuery.data?.total === 1 ? "case" : "cases"}`
            )}
          </span>
        </div>
        {checked.size > 0 && (
          <BulkBar
            projectId={projectId}
            ids={[...checked]}
            suites={suites}
            canEdit={canEdit}
            canDelete={canDelete}
            onDone={() => setChecked(new Set())}
          />
        )}
        <div className="min-h-0 flex-1 overflow-y-auto">
          {items.length === 0 && !casesQuery.isPending ? (
            <div className="p-6">
              <EmptyState
                icon={ListChecks}
                title={
                  filtered
                    ? "No test cases match"
                    : suites.length
                      ? "No test cases here yet"
                      : "Start your test case repository"
                }
                text={
                  filtered
                    ? "Try another search or filter."
                    : suites.length
                      ? "Add a test case, or import your spreadsheet."
                      : "Create a suite with the + next to Suites, or import a spreadsheet: suites and sections are created for you."
                }
                action={
                  canEdit && !filtered ? (
                    <Button
                      variant="secondary"
                      onClick={() => setImporting(true)}
                    >
                      <FileUp className="size-4" /> Import CSV
                    </Button>
                  ) : undefined
                }
              />
            </div>
          ) : (
            <CaseTable
              projectId={projectId}
              items={items}
              selectedId={selectedId}
              onSelect={(id) => update({ case: id })}
              checked={checked}
              setChecked={setChecked}
              selectable={canEdit || canDelete}
              reorderable={reorderable}
              sectionId={scope.sectionId}
              queryKey={keys.caseList(
                projectId,
                query as Record<string, unknown>,
              )}
            />
          )}
          {casesQuery.data && casesQuery.data.total > items.length && (
            <p className="px-4 py-3 text-xs text-muted">
              Showing the first {items.length} of {casesQuery.data.total}. Pick
              a suite or section, or search, to narrow the list.
            </p>
          )}
        </div>
      </section>

      {selectedId && (
        <aside className="w-[30rem] shrink-0 border-l border-border bg-surface">
          <CaseDetailPane
            key={selectedId}
            caseId={selectedId}
            projectId={projectId}
            suites={suites}
            canEdit={canEdit}
            canDelete={canDelete}
            onEdit={() => setEditor({ kind: "edit", caseId: selectedId })}
            onClose={() => update({ case: null })}
          />
        </aside>
      )}

      {editor && (editor.kind === "create" || editingCase.data) && (
        <CaseEditor
          projectId={projectId}
          suites={suites}
          mode={
            editor.kind === "edit"
              ? { kind: "edit", testCase: editingCase.data! }
              : editor
          }
          onClose={() => setEditor(null)}
          onSaved={(saved) => {
            setEditor(null);
            update({ case: saved.id });
          }}
        />
      )}
      {importing && (
        <ImportModal
          projectId={projectId}
          onClose={() => setImporting(false)}
        />
      )}
    </div>
  );
}

function SortableRow({
  id,
  disabled,
  children,
  className,
  onClick,
}: {
  id: string;
  disabled: boolean;
  children: (handle: React.ReactNode) => React.ReactNode;
  className: string;
  onClick: () => void;
}) {
  const {
    attributes,
    listeners,
    setNodeRef,
    transform,
    transition,
    isDragging,
  } = useSortable({ id, disabled });
  return (
    <tr
      ref={setNodeRef}
      style={{ transform: CSS.Transform.toString(transform), transition }}
      className={clsx(
        className,
        isDragging && "relative z-10 bg-surface shadow",
      )}
      onClick={onClick}
    >
      {children(
        disabled ? null : (
          <button
            type="button"
            className="cursor-grab touch-none rounded p-0.5 text-muted hover:text-fg"
            aria-label="Drag to reorder"
            onClick={(e) => e.stopPropagation()}
            {...attributes}
            {...listeners}
          >
            <GripVertical className="size-3.5" />
          </button>
        ),
      )}
    </tr>
  );
}

function CaseTable({
  projectId,
  items,
  selectedId,
  onSelect,
  checked,
  setChecked,
  selectable,
  reorderable,
  sectionId,
  queryKey,
}: {
  projectId: string;
  items: CaseSummary[];
  selectedId: string | null;
  onSelect: (id: string) => void;
  checked: Set<string>;
  setChecked: (s: Set<string>) => void;
  selectable: boolean;
  reorderable: boolean;
  sectionId?: string;
  queryKey: readonly unknown[];
}) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
    useSensor(KeyboardSensor, {
      coordinateGetter: sortableKeyboardCoordinates,
    }),
  );
  const reorder = useMutation({
    mutationFn: (ids: string[]) =>
      api(`/sections/${sectionId}/cases/reorder`, {
        method: "POST",
        body: { ids },
      }),
    onError: (e) => toast(errorText(e), "error"),
    onSettled: () =>
      queryClient.invalidateQueries({ queryKey: keys.cases(projectId) }),
  });

  function onDragEnd({ active, over }: DragEndEvent) {
    if (!over || active.id === over.id) return;
    const ids = items.map((c) => c.id);
    const next = arrayMove(
      ids,
      ids.indexOf(String(active.id)),
      ids.indexOf(String(over.id)),
    );
    queryClient.setQueryData<CasePage>(
      queryKey,
      (old) =>
        old && {
          ...old,
          items: next.map((id) => old.items.find((c) => c.id === id)!),
        },
    );
    reorder.mutate(next);
  }

  const { byId: statusById } = useStatusMap();
  const allChecked = items.length > 0 && items.every((c) => checked.has(c.id));
  return (
    <DndContext
      sensors={sensors}
      collisionDetection={closestCenter}
      onDragEnd={onDragEnd}
    >
      <table className="w-full text-sm">
        <thead className="sticky top-0 z-[1] bg-surface-2 text-left text-xs text-muted">
          <tr>
            <th className="w-8 px-2 py-2">
              {selectable && (
                <Checkbox
                  aria-label="Select all"
                  checked={allChecked}
                  onChange={() =>
                    setChecked(
                      allChecked ? new Set() : new Set(items.map((c) => c.id)),
                    )
                  }
                />
              )}
            </th>
            <th className="w-20 py-2 font-medium">Key</th>
            <th className="py-2 font-medium">Title</th>
            <th className="w-24 py-2 font-medium">Priority</th>
            <th className="w-28 py-2 font-medium">Type</th>
            <th className="w-24 py-2 font-medium">Trend</th>
            <th className="w-20 py-2 pr-4 text-right font-medium">Estimate</th>
          </tr>
        </thead>
        <SortableContext
          items={items.map((c) => c.id)}
          strategy={verticalListSortingStrategy}
        >
          <tbody>
            {items.map((c) => (
              <SortableRow
                key={c.id}
                id={c.id}
                disabled={!reorderable}
                onClick={() => onSelect(c.id)}
                className={clsx(
                  "cursor-pointer border-b border-border",
                  selectedId === c.id
                    ? "bg-brand-soft/60"
                    : "hover:bg-surface-2",
                )}
              >
                {(handle) => (
                  <>
                    <td
                      className="px-2 py-2"
                      onClick={(e) => e.stopPropagation()}
                    >
                      <div className="flex items-center gap-0.5">
                        {selectable && (
                          <Checkbox
                            aria-label={`Select ${c.key}`}
                            checked={checked.has(c.id)}
                            onChange={() => {
                              const next = new Set(checked);
                              if (next.has(c.id)) next.delete(c.id);
                              else next.add(c.id);
                              setChecked(next);
                            }}
                          />
                        )}
                        {handle}
                      </div>
                    </td>
                    <td className="py-2 font-medium whitespace-nowrap text-muted">
                      {c.key}
                      {c.is_automated && (
                        <span title="Automated">
                          <Bot
                            className="ml-1 inline size-3.5 align-[-2px]"
                            aria-hidden
                          />
                          <span className="sr-only">Automated</span>
                        </span>
                      )}
                    </td>
                    <td className="py-2 pr-3">
                      <span className="line-clamp-2">{c.title}</span>
                    </td>
                    <td className="py-2">
                      <PriorityBadge priority={c.priority} />
                    </td>
                    <td className="py-2 text-muted">{c.type_name ?? ""}</td>
                    <td className="py-2">
                      <TrendDots trend={c.trend} byId={statusById} />
                    </td>
                    <td className="py-2 pr-4 text-right text-muted tabular-nums">
                      {formatMinutes(c.estimate_minutes)}
                    </td>
                  </>
                )}
              </SortableRow>
            ))}
          </tbody>
        </SortableContext>
      </table>
    </DndContext>
  );
}

function BulkBar({
  projectId,
  ids,
  suites,
  canEdit,
  canDelete,
  onDone,
}: {
  projectId: string;
  ids: string[];
  suites: import("../../api/types").Suite[];
  canEdit: boolean;
  canDelete: boolean;
  onDone: () => void;
}) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [moveTo, setMoveTo] = useState("");
  const [confirmDelete, setConfirmDelete] = useState(false);
  const bulk = useMutation({
    mutationFn: (body: Record<string, unknown>) =>
      api<{ count: number }>(`/projects/${projectId}/cases/bulk`, {
        method: "POST",
        body: { ids, ...body },
      }),
    onSuccess: (r, body) => {
      const verb =
        body.action === "delete"
          ? "Deleted"
          : body.action === "move"
            ? "Moved"
            : "Updated";
      toast(`${verb} ${r.count} test case${r.count === 1 ? "" : "s"}`);
      queryClient.invalidateQueries({ queryKey: keys.cases(projectId) });
      queryClient.invalidateQueries({ queryKey: keys.suites(projectId) });
      ids.forEach((id) =>
        queryClient.invalidateQueries({ queryKey: keys.testCase(id) }),
      );
      setConfirmDelete(false);
      onDone();
    },
    onError: (e) => toast(errorText(e), "error"),
  });

  return (
    <div className="flex flex-wrap items-center gap-2 border-b border-border bg-brand-soft/50 px-4 py-2 text-sm">
      <span className="font-medium">{ids.length} selected</span>
      {canEdit && (
        <>
          <Select
            aria-label="Move to section"
            className="h-8 w-48"
            value={moveTo}
            onChange={(e) => setMoveTo(e.target.value)}
          >
            <option value="">Move to section…</option>
            {suites.map((s) => (
              <optgroup key={s.id} label={s.name}>
                {s.sections.map((x) => (
                  <option key={x.id} value={x.id}>
                    {x.name}
                  </option>
                ))}
              </optgroup>
            ))}
          </Select>
          <Button
            size="sm"
            variant="secondary"
            disabled={!moveTo}
            loading={bulk.isPending && bulk.variables?.action === "move"}
            onClick={() => bulk.mutate({ action: "move", section_id: moveTo })}
          >
            <FolderInput className="size-4" /> Move
          </Button>
          <Select
            aria-label="Set priority"
            className="h-8 w-40"
            value=""
            onChange={(e) =>
              e.target.value &&
              bulk.mutate({ action: "update", priority: e.target.value })
            }
          >
            <option value="">Set priority…</option>
            {PRIORITIES.map((p) => (
              <option key={p.value} value={p.value}>
                {p.label}
              </option>
            ))}
          </Select>
          <Select
            aria-label="Set automated"
            className="h-8 w-40"
            value=""
            onChange={(e) =>
              e.target.value &&
              bulk.mutate({
                action: "update",
                is_automated: e.target.value === "yes",
              })
            }
          >
            <option value="">Set automated…</option>
            <option value="yes">Automated</option>
            <option value="no">Manual</option>
          </Select>
        </>
      )}
      {canDelete && (
        <Button
          size="sm"
          variant="ghost"
          className="text-danger"
          onClick={() => setConfirmDelete(true)}
        >
          <Trash2 className="size-4" /> Delete
        </Button>
      )}
      <button
        className="ml-auto text-xs text-muted hover:text-fg"
        onClick={onDone}
      >
        Clear selection
      </button>
      <Modal
        open={confirmDelete}
        onOpenChange={setConfirmDelete}
        title={`Delete ${ids.length} test case${ids.length === 1 ? "" : "s"}?`}
        footer={
          <>
            <Button variant="secondary" onClick={() => setConfirmDelete(false)}>
              Cancel
            </Button>
            <Button
              variant="danger"
              loading={bulk.isPending}
              onClick={() => bulk.mutate({ action: "delete" })}
            >
              Delete
            </Button>
          </>
        }
      >
        <p className="text-sm">
          They go to the recycle bin. Test runs that already include them keep
          the versions they ran.
        </p>
      </Modal>
    </div>
  );
}
