import * as Popover from "@radix-ui/react-popover";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { AtSign, Bell, Bug, PlayCircle } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router";

import { api } from "../api/client";
import { keys, useNotifications } from "../api/hooks";
import type { AppNotification, NotificationKind } from "../api/types";
import { timeAgo } from "../lib/format";

const ICONS: Record<NotificationKind, typeof Bell> = {
  mention: AtSign,
  run_assigned: PlayCircle,
  issue_assigned: Bug,
};

export function useMarkRead() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: { ids?: string[]; all?: boolean }) =>
      api("/me/notifications/read", { method: "POST", body }),
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: keys.notifications }),
  });
}

export function NotificationRow({
  n,
  onOpen,
}: {
  n: AppNotification;
  onOpen: (n: AppNotification) => void;
}) {
  const Icon = ICONS[n.kind] ?? Bell;
  return (
    <button
      type="button"
      onClick={() => onOpen(n)}
      className={clsx(
        "flex w-full gap-3 px-3 py-2.5 text-left hover:bg-surface-2",
        !n.read && "bg-brand-soft/40",
      )}
    >
      <Icon className="mt-0.5 size-4 shrink-0 text-muted" aria-hidden />
      <span className="min-w-0 flex-1">
        <span className={clsx("block text-sm", !n.read && "font-medium")}>
          {n.title}
        </span>
        {n.text && (
          <span className="mt-0.5 line-clamp-2 block text-xs text-muted">
            {n.text}
          </span>
        )}
        <span className="mt-0.5 block text-xs text-muted">
          {timeAgo(n.created_at)}
        </span>
      </span>
      {!n.read && (
        <span className="mt-1.5 size-2 shrink-0 rounded-full bg-brand">
          <span className="sr-only">Unread</span>
        </span>
      )}
    </button>
  );
}

/** Top-bar bell: unread count, the latest notifications, mark all read. Refreshes every 30 s. */
export function NotificationBell() {
  const { data } = useNotifications();
  const [open, setOpen] = useState(false);
  const markRead = useMarkRead();
  const navigate = useNavigate();
  const unread = data?.unread ?? 0;

  function openOne(n: AppNotification) {
    if (!n.read) markRead.mutate({ ids: [n.id] });
    setOpen(false);
    navigate(n.path);
  }

  return (
    <Popover.Root open={open} onOpenChange={setOpen}>
      <Popover.Trigger
        className="relative rounded-md p-2 text-muted hover:bg-surface-2 hover:text-fg"
        aria-label={
          unread ? `Notifications, ${unread} unread` : "Notifications"
        }
      >
        <Bell className="size-5" />
        {unread > 0 && (
          <span className="absolute top-1 right-1 flex min-w-4 items-center justify-center rounded-full bg-danger px-1 text-[10px] leading-4 font-semibold text-white tabular-nums">
            {unread > 99 ? "99+" : unread}
          </span>
        )}
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content
          align="end"
          sideOffset={6}
          className="z-50 w-96 overflow-hidden rounded-lg border border-border bg-surface shadow-lg"
        >
          <div className="flex items-center border-b border-border px-3 py-2">
            <h2 className="text-sm font-semibold">Notifications</h2>
            {unread > 0 && (
              <button
                type="button"
                className="ml-auto text-xs text-brand hover:underline"
                onClick={() => markRead.mutate({ all: true })}
              >
                Mark all read
              </button>
            )}
          </div>
          <div className="max-h-[60vh] divide-y divide-border overflow-y-auto">
            {!data?.items.length ? (
              <p className="px-3 py-6 text-center text-sm text-muted">
                Nothing yet. You'll be told here when someone mentions you or
                assigns you work.
              </p>
            ) : (
              data.items.map((n) => (
                <NotificationRow key={n.id} n={n} onOpen={openOne} />
              ))
            )}
          </div>
          <div className="border-t border-border px-3 py-2 text-xs text-muted">
            Email settings are in your{" "}
            <Link
              to="/profile"
              className="text-brand hover:underline"
              onClick={() => setOpen(false)}
            >
              profile
            </Link>
            .
          </div>
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}
