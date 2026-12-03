import { MutationCache, QueryCache, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { RouterProvider } from "react-router";

import { ApiError } from "./api/client";
import { keys } from "./api/hooks";
import { ToastProvider } from "./components/ui/Toast";
import { APP_NAME } from "./config";
import "./index.css";
import { initTheme } from "./lib/theme";
import { router } from "./router";

initTheme();
document.title = APP_NAME;

// Any 401 means the session ended (signed out elsewhere, deactivated, expired):
// re-check /me, which sends the user to the sign-in page.
// The /me query itself is skipped: its own 401 is what RequireAuth reacts to, and
// re-fetching it from here would loop forever.
function onError(error: unknown, queryKey?: readonly unknown[]) {
  if (queryKey && JSON.stringify(queryKey) === JSON.stringify(keys.me)) return;
  if (error instanceof ApiError && error.status === 401 && !location.pathname.startsWith("/login")) {
    queryClient.invalidateQueries({ queryKey: keys.me });
  }
}

const queryClient = new QueryClient({
  queryCache: new QueryCache({ onError: (error, query) => onError(error, query.queryKey) }),
  mutationCache: new MutationCache({ onError: (error) => onError(error) }),
  defaultOptions: {
    queries: {
      staleTime: 10_000,
      refetchOnWindowFocus: true,
      retry: (count, error) => !(error instanceof ApiError && error.status < 500) && count < 2,
    },
  },
});

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <RouterProvider router={router} />
      </ToastProvider>
    </QueryClientProvider>
  </StrictMode>,
);
