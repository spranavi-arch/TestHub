import * as Dialog from "@radix-ui/react-dialog";
import clsx from "clsx";
import {
  Bug,
  Clock,
  FileCheck2,
  FolderKanban,
  Layers,
  ListChecks,
  PlayCircle,
  Search,
  type LucideIcon,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router";

import { useSearch } from "../api/hooks";
import type { SearchItem, SearchKind } from "../api/types";
import { Spinner } from "../components/ui/Spinner";

const KINDS: Record<SearchKind, { label: string; icon: LucideIcon }> = {
  case: { label: "Test cases", icon: ListChecks },
  run: { label: "Test runs", icon: PlayCircle },
  plan: { label: "Test plans", icon: Layers },
  issue: { label: "Issues", icon: Bug },
  requirement: { label: "Requirements", icon: FileCheck2 },
  project: { label: "Projects", icon: FolderKanban },
};
const RECENT_MAX = 8;

const recentKey = (userId: string) => `testhub.search.recent.${userId}`;

function loadRecent(userId: string): SearchItem[] {
  try {
    const raw = JSON.parse(localStorage.getItem(recentKey(userId)) ?? "[]");
    return Array.isArray(raw) ? raw.slice(0, RECENT_MAX) : [];
  } catch {
    return [];
  }
}

function saveRecent(userId: string, item: SearchItem) {
  const next = [
    item,
    ...loadRecent(userId).filter((r) => r.id !== item.id),
  ].slice(0, RECENT_MAX);
  localStorage.setItem(recentKey(userId), JSON.stringify(next));
}

/** The Ctrl K / ⌘K search box: every project you can see, grouped by kind. */
export function SearchPalette({
  open,
  onOpenChange,
  userId,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  userId: string;
}) {
  const navigate = useNavigate();
  const [text, setText] = useState("");
  const [q, setQ] = useState("");
  const [active, setActive] = useState(0);
  const listRef = useRef<HTMLDivElement>(null);
  const search = useSearch(q);

  useEffect(() => {
    const t = setTimeout(() => setQ(text.trim()), 200);
    return () => clearTimeout(t);
  }, [text]);

  // Start fresh each time it opens.
  useEffect(() => {
    if (open) {
      setText("");
      setQ("");
      setActive(0);
    }
  }, [open]);

  const searching = q.length >= 2;
  const groups = useMemo(() => {
    if (!searching) {
      const recent = open ? loadRecent(userId) : [];
      return recent.length
        ? [{ label: "Recent", recent: true, items: recent }]
        : [];
    }
    return (search.data?.groups ?? []).map((g) => ({
      label: KINDS[g.kind].label,
      recent: false,
      items: g.items,
    }));
  }, [searching, search.data, open, userId]);
  const flat = groups.flatMap((g) => g.items);

  useEffect(() => setActive(0), [search.data, searching]);
  useEffect(() => {
    listRef.current
      ?.querySelector(`[data-index="${active}"]`)
      ?.scrollIntoView({ block: "nearest" });
  }, [active]);

  function choose(item: SearchItem) {
    saveRecent(userId, item);
    onOpenChange(false);
    navigate(item.path);
  }

  function onKeyDown(e: React.KeyboardEvent) {
    if (e.key === "ArrowDown" && flat.length) {
      e.preventDefault();
      setActive((i) => (i + 1) % flat.length);
    } else if (e.key === "ArrowUp" && flat.length) {
      e.preventDefault();
      setActive((i) => (i - 1 + flat.length) % flat.length);
    } else if (e.key === "Enter" && flat[active]) {
      e.preventDefault();
      choose(flat[active]);
    }
  }

  let index = -1;
  const optionId = (i: number) => `search-option-${i}`;

  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-40 bg-black/45" />
        <Dialog.Content
          className="fixed top-[12vh] left-1/2 z-50 flex max-h-[70vh] w-[calc(100vw-2rem)] max-w-xl -translate-x-1/2 flex-col overflow-hidden rounded-xl border border-border bg-surface shadow-2xl"
          aria-describedby={undefined}
        >
          <Dialog.Title className="sr-only">Search TestHub</Dialog.Title>
          <div className="flex items-center gap-2 border-b-2 border-border px-4 focus-within:border-brand">
            <Search className="size-4 shrink-0 text-muted" aria-hidden />
            <input
              autoFocus
              role="combobox"
              aria-label="Search test cases, runs, plans, issues and requirements"
              aria-expanded={flat.length > 0}
              aria-controls="search-results"
              aria-activedescendant={flat.length ? optionId(active) : undefined}
              aria-autocomplete="list"
              className="focus-in-row h-12 w-full bg-transparent text-sm placeholder:text-muted"
              placeholder="Search by name, key (MM-12, MM-R3) or ID"
              value={text}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={onKeyDown}
            />
            {searching && search.isFetching && <Spinner className="size-4" />}
            <kbd className="rounded border border-border px-1.5 text-[10px] text-muted">
              Esc
            </kbd>
          </div>
          <div
            ref={listRef}
            id="search-results"
            role="listbox"
            aria-label="Results"
            className="overflow-y-auto py-2"
          >
            {groups.map((g) => (
              <div key={g.label} role="group" aria-label={g.label}>
                <p className="px-4 pt-2 pb-1 text-xs font-medium text-muted">
                  {g.label}
                </p>
                {g.items.map((item) => {
                  index += 1;
                  const i = index;
                  const Icon = g.recent ? Clock : KINDS[item.kind].icon;
                  return (
                    <div
                      key={`${item.kind}-${item.id}`}
                      id={optionId(i)}
                      data-index={i}
                      role="option"
                      aria-selected={i === active}
                      onMouseMove={() => setActive(i)}
                      onClick={() => choose(item)}
                      className={clsx(
                        "mx-2 flex cursor-pointer items-center gap-3 rounded-md px-2 py-2 text-sm",
                        i === active && "bg-brand-soft/60",
                      )}
                    >
                      <Icon
                        className="size-4 shrink-0 text-muted"
                        aria-hidden
                      />
                      <span className="w-20 shrink-0 font-medium whitespace-nowrap text-muted">
                        {item.key}
                      </span>
                      <span className="min-w-0 flex-1 truncate">
                        {item.title}
                      </span>
                      {item.kind !== "project" && (
                        <span className="shrink-0 text-xs text-muted">
                          {item.project_key}
                        </span>
                      )}
                    </div>
                  );
                })}
              </div>
            ))}
            {searching && !search.isPending && flat.length === 0 && (
              <p className="px-4 py-6 text-center text-sm text-muted">
                {search.isError
                  ? "Search failed. Try again."
                  : `Nothing matches “${q}”.`}
              </p>
            )}
            {!searching && flat.length === 0 && (
              <p className="px-4 py-6 text-center text-sm text-muted">
                Type at least 2 characters. Search covers every project you can
                see.
              </p>
            )}
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
