import clsx from "clsx";
import { Loader2 } from "lucide-react";
import { useCallback, useEffect, useRef, useState, type ComponentProps, type ReactNode } from "react";

import { api } from "./lib/api";

export function Button({
  variant = "primary",
  size = "md",
  loading = false,
  className,
  children,
  disabled,
  ...rest
}: ComponentProps<"button"> & { variant?: "primary" | "secondary" | "ghost" | "danger"; size?: "sm" | "md"; loading?: boolean }) {
  return (
    <button
      type="button"
      disabled={disabled || loading}
      className={clsx(
        "inline-flex items-center justify-center gap-1.5 rounded-md font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-50",
        size === "sm" ? "h-7 px-2 text-xs" : "h-8 px-3 text-sm",
        variant === "primary" && "bg-brand text-on-brand hover:bg-brand-hover",
        variant === "secondary" && "border border-border bg-surface hover:bg-surface-2",
        variant === "ghost" && "text-muted hover:bg-surface-2 hover:text-fg",
        variant === "danger" && "bg-danger text-white hover:opacity-90",
        className,
      )}
      {...rest}
    >
      {loading && <Loader2 className="size-3.5 animate-spin" />}
      {children}
    </button>
  );
}

export const inputClass =
  "w-full rounded-md border border-border bg-surface px-2 py-1.5 text-sm outline-none focus:border-brand focus:ring-1 focus:ring-brand";

export function Spinner({ label }: { label?: string }) {
  return (
    <div className="flex items-center justify-center gap-2 py-8 text-muted">
      <Loader2 className="size-4 animate-spin" /> {label}
    </div>
  );
}

export function ErrorBox({ message, action }: { message: string; action?: ReactNode }) {
  return (
    <div role="alert" className="rounded-md border border-danger/40 bg-danger-soft px-3 py-2 text-sm text-danger">
      {message}
      {action && <div className="mt-1.5">{action}</div>}
    </div>
  );
}

export function Note({ children }: { children: ReactNode }) {
  return <p className="rounded-md border border-border bg-surface-2 px-3 py-2 text-sm text-muted">{children}</p>;
}

/** Loads data when `deps` change; `reload()` fetches again. Errors go to `onError` too. */
export function useLoad<T>(load: () => Promise<T>, deps: unknown[]) {
  const [state, setState] = useState<{ data?: T; error?: unknown; loading: boolean }>({ loading: true });
  const [tick, setTick] = useState(0);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const run = useCallback(load, deps);
  useEffect(() => {
    let live = true;
    setState((s) => ({ ...s, loading: true }));
    run().then(
      (data) => live && setState({ data, loading: false }),
      (error) => live && setState({ error, loading: false }),
    );
    return () => {
      live = false;
    };
  }, [run, tick]);
  return { ...state, reload: () => setTick((t) => t + 1) };
}

const INLINE_IMAGE = /^\/api\/v1\/attachments\/([0-9a-f-]{36})\/raw$/i;

/** Stored rich text (steps, preconditions, comments), styled like the web app (richtext.css).
 * Pictures in it point at TestHub's own address, which needs the web's sign-in cookie; the panel
 * signs in with a token instead, so it asks for each picture's short-lived link. */
export function Rich({ html, className }: { html: string; className?: string }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const images = [...(ref.current?.querySelectorAll("img") ?? [])];
    for (const img of images) {
      const id = INLINE_IMAGE.exec(img.getAttribute("src") ?? "")?.[1];
      if (!id) continue;
      img.removeAttribute("src");
      api<{ download_url: string }>(`/attachments/${id}`)
        .then((a) => (img.src = a.download_url))
        .catch(() => (img.alt = img.alt || "Picture not available"));
    }
  }, [html]);
  return <div ref={ref} className={clsx("rt", className)} dangerouslySetInnerHTML={{ __html: html }} />;
}
