import clsx from "clsx";
import type { ComponentProps, InputHTMLAttributes } from "react";

const base =
  "rounded-md border border-border bg-surface px-3 text-sm text-fg placeholder:text-muted " +
  "focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/25 disabled:opacity-60";

/** Full width unless the caller passes its own width (clsx can't override w-full, so leave it out). */
const width = (className?: string) =>
  className && /(^|\s)(w-|max-w-|flex-1)/.test(className) ? null : "w-full";

export function Input({ className, ...rest }: ComponentProps<"input">) {
  return (
    <input
      className={clsx(base, width(className), "h-10", className)}
      {...rest}
    />
  );
}

export function Textarea({ className, ...rest }: ComponentProps<"textarea">) {
  return (
    <textarea
      className={clsx(base, width(className), "min-h-24 py-2", className)}
      {...rest}
    />
  );
}

export function Select({
  className,
  children,
  ...rest
}: ComponentProps<"select">) {
  return (
    <select
      className={clsx(base, width(className), "h-10 pr-8", className)}
      {...rest}
    >
      {children}
    </select>
  );
}

export function Checkbox({
  className,
  ...rest
}: Omit<InputHTMLAttributes<HTMLInputElement>, "type">) {
  return (
    <input
      type="checkbox"
      className={clsx("size-4 rounded accent-brand", className)}
      {...rest}
    />
  );
}
