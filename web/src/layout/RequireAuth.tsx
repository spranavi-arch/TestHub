import { useEffect, type ReactNode } from "react";
import { Navigate, useLocation } from "react-router";

import { ApiError } from "../api/client";
import { useMe } from "../api/hooks";
import { PageSpinner } from "../components/ui/Spinner";
import { applyTheme } from "../lib/theme";

export function RequireAuth({ children }: { children: ReactNode }) {
  const { data: me, error, isPending, refetch } = useMe();
  const location = useLocation();

  useEffect(() => {
    if (me) applyTheme(me.user.theme);
  }, [me]);

  if (isPending) return <PageSpinner />;
  if (error instanceof ApiError && error.status === 401) {
    return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  }
  if (error || !me) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-3 text-center">
        <p className="text-muted">
          Can't reach the server. Is the API running?
        </p>
        <button className="text-brand underline" onClick={() => refetch()}>
          Try again
        </button>
      </div>
    );
  }
  return <>{children}</>;
}
