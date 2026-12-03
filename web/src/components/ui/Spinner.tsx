import clsx from "clsx";

export function Spinner({ className }: { className?: string }) {
  return (
    <span
      role="status"
      aria-label="Loading"
      className={clsx("inline-block animate-spin rounded-full border-2 border-current border-r-transparent", className ?? "size-5")}
    />
  );
}

export function PageSpinner() {
  return (
    <div className="flex h-full min-h-40 items-center justify-center text-muted">
      <Spinner className="size-6" />
    </div>
  );
}
