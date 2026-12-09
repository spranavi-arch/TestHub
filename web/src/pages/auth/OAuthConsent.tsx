import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { useState } from "react";
import { useLocation, useNavigate, useParams } from "react-router";

import { api, errorText } from "../../api/client";
import type { ConsentRequest, TokenScope } from "../../api/types";
import { Button } from "../../components/ui/Button";
import { FormError } from "../../components/ui/Field";
import { PageSpinner } from "../../components/ui/Spinner";
import { AuthLayout } from "./AuthLayout";

const NOT_USABLE: Record<
  Exclude<ConsentRequest["status"], "valid">,
  [string, string]
> = {
  used: ["Already answered", "This connection request has already been answered."],
  expired: ["Request expired", "This connection request has expired."],
  invalid: [
    "Request not found",
    "This connection request doesn't exist. The link may be incomplete.",
  ],
};

const ACCESS: { scope: TokenScope; label: string; text: string }[] = [
  {
    scope: "read",
    label: "Read only",
    text: "It can look things up: cases, runs, results, issues. It can't change anything.",
  },
  {
    scope: "write",
    label: "Read and write",
    text: "It can also add results, create and edit cases, runs and issues, as you.",
  },
];

/** "Claude wants to use TestHub as you" (5B). Reached from an app's /authorize, behind sign-in. */
export function OAuthConsent() {
  const { id = "" } = useParams();
  const [scope, setScope] = useState<TokenScope>("read");
  const [leaving, setLeaving] = useState(false);
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const location = useLocation();

  const request = useQuery({
    queryKey: ["oauth-request", id],
    queryFn: () => api<ConsentRequest>(`/oauth/requests/${id}`),
    retry: false,
  });
  const decide = useMutation({
    mutationFn: (decision: "allow" | "deny") =>
      api<{ redirect_url: string }>(`/oauth/requests/${id}`, {
        method: "POST",
        body: { decision, scope },
      }),
    onSuccess: ({ redirect_url }) => {
      setLeaving(true);
      window.location.assign(redirect_url);
    },
  });
  const switchAccount = useMutation({
    mutationFn: () => api("/auth/logout", { method: "POST" }),
    onSettled: () => {
      queryClient.clear();
      navigate("/login", { state: { from: location.pathname } });
    },
  });

  if (request.isPending) return <PageSpinner />;
  const r = request.data;
  const state = r?.status ?? "invalid";
  if (state !== "valid" || !r) {
    const [title, text] = NOT_USABLE[state === "valid" ? "invalid" : state];
    return (
      <AuthLayout title={title}>
        <p className="text-sm text-muted">
          {text} Start again from Claude or ChatGPT: click Connect next to
          TestHub.
        </p>
      </AuthLayout>
    );
  }

  if (leaving) {
    return (
      <AuthLayout title={`Returning you to ${r.app_name ?? "the app"}`}>
        <p className="text-sm text-muted">You can close this tab if it stays open.</p>
      </AuthLayout>
    );
  }

  // "An app on this computer (…)" reads as "an app…" inside a sentence.
  const name = r.app_name ?? "An app";
  const app = name.startsWith("An app") ? "a" + name.slice(1) : name;
  const App = app.charAt(0).toUpperCase() + app.slice(1);
  const extension = r.kind === "extension";
  return (
    <AuthLayout
      title={
        extension
          ? "Sign in to the TestHub browser extension"
          : `Connect ${app} to TestHub`
      }
      subtitle={
        extension ? (
          "The side panel in Chrome or Edge on this computer"
        ) : (
          <>
            Requested from{" "}
            <span className="font-medium text-fg">{r.app_host}</span>
          </>
        )
      }
    >
      <div className="space-y-5 text-sm">
        <p>
          {App} wants to use TestHub as{" "}
          <span className="font-medium">{r.user_name}</span> ({r.user_email}) in{" "}
          <span className="font-medium">{r.org_name}</span>. It can do only
          what your role allows.
        </p>

        {r.refused ? (
          <p className="rounded-md border border-border bg-surface-2 px-3 py-2">
            {r.refused}, so {app} can&apos;t connect. Ask an administrator if
            you need it.
          </p>
        ) : extension ? (
          <p className="rounded-md border border-border bg-surface-2 px-3 py-2">
            It can show your projects and runs, record results with
            screenshots, and create runs, as you.
          </p>
        ) : (
          <fieldset className="space-y-2">
            <legend className="mb-1.5 font-medium">What it may do</legend>
            {ACCESS.filter((a) => a.scope === "read" || r.write_allowed).map(
              (a) => (
                <label
                  key={a.scope}
                  className={clsx(
                    "flex cursor-pointer gap-3 rounded-md border px-3 py-2",
                    scope === a.scope
                      ? "border-brand bg-surface-2"
                      : "border-border",
                  )}
                >
                  <input
                    type="radio"
                    name="scope"
                    className="mt-1"
                    checked={scope === a.scope}
                    onChange={() => setScope(a.scope)}
                  />
                  <span>
                    <span className="block font-medium">{a.label}</span>
                    <span className="block text-muted">{a.text}</span>
                  </span>
                </label>
              ),
            )}
            {!r.write_allowed && (
              <p className="text-xs text-muted">
                Your organisation allows read-only access only.
              </p>
            )}
          </fieldset>
        )}

        <FormError message={decide.error ? errorText(decide.error) : null} />
        <div className="flex gap-2">
          <Button
            variant="secondary"
            className="flex-1"
            loading={decide.isPending && decide.variables === "deny"}
            disabled={decide.isPending}
            onClick={() => decide.mutate("deny")}
          >
            {r.refused ? `Back to ${app}` : "Deny"}
          </Button>
          {!r.refused && (
            <Button
              className="flex-1"
              loading={decide.isPending && decide.variables === "allow"}
              disabled={decide.isPending}
              onClick={() => decide.mutate("allow")}
            >
              Allow
            </Button>
          )}
        </div>
        <p className="text-center text-xs text-muted">
          {!r.refused && "Disconnect it any time in Profile › Connected apps. "}
          <button
            type="button"
            className="font-medium text-brand hover:underline"
            onClick={() => switchAccount.mutate()}
          >
            Not you?
          </button>
        </p>
      </div>
    </AuthLayout>
  );
}
