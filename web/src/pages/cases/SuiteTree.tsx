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
  ChevronDown,
  ChevronRight,
  FolderOpen,
  GripVertical,
  Layers,
  MoreHorizontal,
  Pencil,
  Plus,
  Trash2,
} from "lucide-react";
import { useState, type FormEvent, type ReactNode } from "react";

import { api, errorText } from "../../api/client";
import { keys } from "../../api/hooks";
import type { Section, Suite } from "../../api/types";
import { Button } from "../../components/ui/Button";
import { Field, FormError } from "../../components/ui/Field";
import { Input } from "../../components/ui/Input";
import {
  MenuContent,
  MenuItem,
  MenuRoot,
  MenuSeparator,
  MenuTrigger,
} from "../../components/ui/Menu";
import { Modal } from "../../components/ui/Modal";
import { useToast } from "../../components/ui/Toast";

export interface Scope {
  suiteId?: string;
  sectionId?: string;
}

interface Props {
  projectId: string;
  suites: Suite[];
  scope: Scope;
  onScope: (scope: Scope) => void;
  canEdit: boolean;
  canDelete: boolean;
}

type Dialog =
  | { kind: "new-suite" }
  | { kind: "new-section"; suite: Suite }
  | { kind: "rename-suite"; suite: Suite }
  | { kind: "rename-section"; section: Section }
  | { kind: "delete-suite"; suite: Suite }
  | { kind: "delete-section"; section: Section };

function Sortable({
  id,
  disabled,
  children,
}: {
  id: string;
  disabled: boolean;
  children: (handle: ReactNode) => ReactNode;
}) {
  const {
    attributes,
    listeners,
    setNodeRef,
    transform,
    transition,
    isDragging,
  } = useSortable({ id, disabled });
  const handle = disabled ? null : (
    <button
      type="button"
      className="cursor-grab touch-none rounded p-0.5 text-muted opacity-0 group-hover:opacity-100 focus:opacity-100"
      aria-label="Drag to reorder"
      {...attributes}
      {...listeners}
    >
      <GripVertical className="size-3.5" />
    </button>
  );
  return (
    <div
      ref={setNodeRef}
      style={{ transform: CSS.Transform.toString(transform), transition }}
      className={clsx(isDragging && "relative z-10 opacity-80")}
    >
      {children(handle)}
    </div>
  );
}

function Row({
  active,
  onClick,
  icon,
  label,
  count,
  handle,
  menu,
  indent,
  toggle,
}: {
  active: boolean;
  onClick: () => void;
  icon: ReactNode;
  label: string;
  count: number;
  handle?: ReactNode;
  menu?: ReactNode;
  indent?: boolean;
  toggle?: ReactNode;
}) {
  return (
    <div
      className={clsx(
        "group flex h-8 items-center gap-1 rounded-md pr-1 text-sm",
        indent ? "pl-6" : "pl-1",
        active ? "bg-brand-soft text-brand" : "hover:bg-surface-2",
      )}
    >
      <span className="w-4">{handle}</span>
      {toggle}
      <button
        type="button"
        onClick={onClick}
        className="flex min-w-0 flex-1 items-center gap-1.5 text-left"
      >
        {icon}
        <span className="truncate">{label}</span>
      </button>
      <span className="text-xs text-muted tabular-nums">{count}</span>
      {menu}
    </div>
  );
}

export function SuiteTree({
  projectId,
  suites,
  scope,
  onScope,
  canEdit,
  canDelete,
}: Props) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());
  const [dialog, setDialog] = useState<Dialog | null>(null);
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 4 } }),
    useSensor(KeyboardSensor, {
      coordinateGetter: sortableKeyboardCoordinates,
    }),
  );
  const total = suites.reduce((n, s) => n + s.case_count, 0);

  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: keys.suites(projectId) });
    queryClient.invalidateQueries({ queryKey: keys.cases(projectId) });
  };

  const reorder = useMutation({
    mutationFn: ({ url, ids }: { url: string; ids: string[] }) =>
      api(url, { method: "POST", body: { ids } }),
    onError: (e) => toast(errorText(e), "error"),
    onSettled: refresh,
  });

  function onDragEnd({ active, over }: DragEndEvent) {
    if (!over || active.id === over.id) return;
    const suiteIds = suites.map((s) => s.id);
    if (
      suiteIds.includes(String(active.id)) &&
      suiteIds.includes(String(over.id))
    ) {
      const ids = arrayMove(
        suiteIds,
        suiteIds.indexOf(String(active.id)),
        suiteIds.indexOf(String(over.id)),
      );
      queryClient.setQueryData<Suite[]>(keys.suites(projectId), (old) =>
        ids.map((id) => old!.find((s) => s.id === id)!),
      );
      reorder.mutate({ url: `/projects/${projectId}/suites/reorder`, ids });
      return;
    }
    const suite = suites.find((s) =>
      s.sections.some((x) => x.id === active.id),
    );
    if (!suite || !suite.sections.some((x) => x.id === over.id)) return; // sections move only within their suite
    const sectionIds = suite.sections.map((x) => x.id);
    const ids = arrayMove(
      sectionIds,
      sectionIds.indexOf(String(active.id)),
      sectionIds.indexOf(String(over.id)),
    );
    queryClient.setQueryData<Suite[]>(keys.suites(projectId), (old) =>
      old!.map((s) =>
        s.id === suite.id
          ? {
              ...s,
              sections: ids.map((id) => s.sections.find((x) => x.id === id)!),
            }
          : s,
      ),
    );
    reorder.mutate({ url: `/suites/${suite.id}/sections/reorder`, ids });
  }

  const toggle = (id: string) =>
    setCollapsed((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  return (
    <div className="flex h-full flex-col">
      <div className="flex items-center justify-between px-3 pt-3 pb-2">
        <h2 className="text-xs font-semibold tracking-wide text-muted uppercase">
          Suites
        </h2>
        {canEdit && (
          <button
            type="button"
            onClick={() => setDialog({ kind: "new-suite" })}
            className="rounded p-1 text-muted hover:bg-surface-2 hover:text-fg"
            aria-label="New suite"
            title="New suite"
          >
            <Plus className="size-4" />
          </button>
        )}
      </div>
      <div className="flex-1 overflow-y-auto px-2 pb-3">
        <Row
          active={!scope.suiteId && !scope.sectionId}
          onClick={() => onScope({})}
          icon={<Layers className="size-4 shrink-0" />}
          label="All test cases"
          count={total}
        />
        <DndContext
          sensors={sensors}
          collisionDetection={closestCenter}
          onDragEnd={onDragEnd}
        >
          <SortableContext
            items={suites.map((s) => s.id)}
            strategy={verticalListSortingStrategy}
          >
            {suites.map((suite) => {
              const open = !collapsed.has(suite.id);
              return (
                <Sortable key={suite.id} id={suite.id} disabled={!canEdit}>
                  {(handle) => (
                    <>
                      <Row
                        active={scope.suiteId === suite.id && !scope.sectionId}
                        onClick={() => onScope({ suiteId: suite.id })}
                        handle={handle}
                        toggle={
                          <button
                            type="button"
                            onClick={() => toggle(suite.id)}
                            className="rounded text-muted hover:text-fg"
                            aria-label={
                              open
                                ? `Collapse ${suite.name}`
                                : `Expand ${suite.name}`
                            }
                          >
                            {open ? (
                              <ChevronDown className="size-4" />
                            ) : (
                              <ChevronRight className="size-4" />
                            )}
                          </button>
                        }
                        icon={<FolderOpen className="size-4 shrink-0" />}
                        label={suite.name}
                        count={suite.case_count}
                        menu={
                          (canEdit || canDelete) && (
                            <ItemMenu label={`Actions for ${suite.name}`}>
                              {canEdit && (
                                <>
                                  <MenuItem
                                    onSelect={() =>
                                      setDialog({ kind: "new-section", suite })
                                    }
                                  >
                                    <Plus className="size-4" /> Add section
                                  </MenuItem>
                                  <MenuItem
                                    onSelect={() =>
                                      setDialog({ kind: "rename-suite", suite })
                                    }
                                  >
                                    <Pencil className="size-4" /> Rename
                                  </MenuItem>
                                </>
                              )}
                              {canDelete && (
                                <>
                                  <MenuSeparator />
                                  <MenuItem
                                    danger
                                    onSelect={() =>
                                      setDialog({ kind: "delete-suite", suite })
                                    }
                                  >
                                    <Trash2 className="size-4" /> Delete suite
                                  </MenuItem>
                                </>
                              )}
                            </ItemMenu>
                          )
                        }
                      />
                      {open && (
                        <SortableContext
                          items={suite.sections.map((x) => x.id)}
                          strategy={verticalListSortingStrategy}
                        >
                          {suite.sections.map((section) => (
                            <Sortable
                              key={section.id}
                              id={section.id}
                              disabled={!canEdit}
                            >
                              {(sectionHandle) => (
                                <Row
                                  indent
                                  active={scope.sectionId === section.id}
                                  onClick={() =>
                                    onScope({
                                      suiteId: suite.id,
                                      sectionId: section.id,
                                    })
                                  }
                                  handle={sectionHandle}
                                  icon={null}
                                  label={section.name}
                                  count={section.case_count}
                                  menu={
                                    (canEdit || canDelete) && (
                                      <ItemMenu
                                        label={`Actions for ${section.name}`}
                                      >
                                        {canEdit && (
                                          <MenuItem
                                            onSelect={() =>
                                              setDialog({
                                                kind: "rename-section",
                                                section,
                                              })
                                            }
                                          >
                                            <Pencil className="size-4" /> Rename
                                          </MenuItem>
                                        )}
                                        {canDelete && (
                                          <MenuItem
                                            danger
                                            onSelect={() =>
                                              setDialog({
                                                kind: "delete-section",
                                                section,
                                              })
                                            }
                                          >
                                            <Trash2 className="size-4" /> Delete
                                            section
                                          </MenuItem>
                                        )}
                                      </ItemMenu>
                                    )
                                  }
                                />
                              )}
                            </Sortable>
                          ))}
                          {canEdit && suite.sections.length === 0 && (
                            <button
                              type="button"
                              onClick={() =>
                                setDialog({ kind: "new-section", suite })
                              }
                              className="ml-11 py-1 text-xs text-brand hover:underline"
                            >
                              Add a section
                            </button>
                          )}
                        </SortableContext>
                      )}
                    </>
                  )}
                </Sortable>
              );
            })}
          </SortableContext>
        </DndContext>
        {suites.length === 0 && (
          <p className="px-2 py-3 text-sm text-muted">
            {canEdit
              ? "Create a suite to group your test cases, e.g. one per feature."
              : "No suites yet."}
          </p>
        )}
      </div>
      {dialog && (
        <TreeDialog
          dialog={dialog}
          projectId={projectId}
          onClose={() => setDialog(null)}
          onDone={(message, deletedScope) => {
            toast(message);
            if (deletedScope) onScope({});
            refresh();
            setDialog(null);
          }}
          scope={scope}
        />
      )}
    </div>
  );
}

function ItemMenu({ label, children }: { label: string; children: ReactNode }) {
  return (
    <MenuRoot>
      <MenuTrigger
        className="rounded p-0.5 text-muted opacity-0 group-hover:opacity-100 hover:text-fg focus:opacity-100 data-[state=open]:opacity-100"
        aria-label={label}
      >
        <MoreHorizontal className="size-4" />
      </MenuTrigger>
      <MenuContent>{children}</MenuContent>
    </MenuRoot>
  );
}

function TreeDialog({
  dialog,
  projectId,
  onClose,
  onDone,
  scope,
}: {
  dialog: Dialog;
  projectId: string;
  onClose: () => void;
  onDone: (message: string, deletedScope?: boolean) => void;
  scope: Scope;
}) {
  const initial =
    dialog.kind === "rename-suite"
      ? dialog.suite.name
      : dialog.kind === "rename-section"
        ? dialog.section.name
        : "";
  const [name, setName] = useState(initial);

  const run = useMutation({
    mutationFn: async () => {
      switch (dialog.kind) {
        case "new-suite":
          await api(`/projects/${projectId}/suites`, {
            method: "POST",
            body: { name },
          });
          return { message: `Suite ${name} created` };
        case "new-section":
          await api(`/suites/${dialog.suite.id}/sections`, {
            method: "POST",
            body: { name },
          });
          return { message: `Section ${name} added to ${dialog.suite.name}` };
        case "rename-suite":
          await api(`/suites/${dialog.suite.id}`, {
            method: "PATCH",
            body: { name },
          });
          return { message: "Suite renamed" };
        case "rename-section":
          await api(`/sections/${dialog.section.id}`, {
            method: "PATCH",
            body: { name },
          });
          return { message: "Section renamed" };
        case "delete-suite":
          await api(`/suites/${dialog.suite.id}`, { method: "DELETE" });
          return {
            message: `Suite ${dialog.suite.name} deleted`,
            deleted: scope.suiteId === dialog.suite.id,
          };
        case "delete-section":
          await api(`/sections/${dialog.section.id}`, { method: "DELETE" });
          return {
            message: `Section ${dialog.section.name} deleted`,
            deleted: scope.sectionId === dialog.section.id,
          };
      }
    },
    onSuccess: (r) => onDone(r.message, r.deleted),
  });

  if (dialog.kind === "delete-suite" || dialog.kind === "delete-section") {
    const item = dialog.kind === "delete-suite" ? dialog.suite : dialog.section;
    const what = dialog.kind === "delete-suite" ? "suite" : "section";
    return (
      <Modal
        open
        onOpenChange={(o) => !o && onClose()}
        title={`Delete ${what} ${item.name}?`}
        footer={
          <>
            <Button variant="secondary" onClick={onClose}>
              Cancel
            </Button>
            <Button
              variant="danger"
              loading={run.isPending}
              onClick={() => run.mutate()}
            >
              Delete {what}
            </Button>
          </>
        }
      >
        <FormError message={run.error ? errorText(run.error) : null} />
        <p className="text-sm">
          {item.case_count
            ? `Its ${item.case_count} test case${item.case_count === 1 ? "" : "s"} ${dialog.kind === "delete-suite" ? "and sections " : ""}will be deleted too.`
            : `This ${what} has no test cases.`}{" "}
          Deleted items go to the recycle bin. Test runs that already include
          these cases keep them.
        </p>
      </Modal>
    );
  }

  const title = {
    "new-suite": "New suite",
    "new-section": `New section in ${dialog.kind === "new-section" ? dialog.suite.name : ""}`,
    "rename-suite": "Rename suite",
    "rename-section": "Rename section",
  }[dialog.kind];

  function submit(e: FormEvent) {
    e.preventDefault();
    run.mutate();
  }

  return (
    <Modal
      open
      onOpenChange={(o) => !o && onClose()}
      title={title}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button
            type="submit"
            form="tree-dialog"
            loading={run.isPending}
            disabled={!name.trim()}
          >
            {dialog.kind.startsWith("new") ? "Create" : "Save"}
          </Button>
        </>
      }
    >
      <form id="tree-dialog" onSubmit={submit} className="space-y-3">
        <FormError message={run.error ? errorText(run.error) : null} />
        <Field label="Name" htmlFor="tree-name">
          <Input
            id="tree-name"
            autoFocus
            required
            maxLength={120}
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        </Field>
      </form>
    </Modal>
  );
}
