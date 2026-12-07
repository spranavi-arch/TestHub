import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router";

import { api, errorText } from "../../api/client";
import { keys } from "../../api/hooks";
import type { Me, ResetLink } from "../../api/types";
import {
  PASSWORD_HINT,
  PASSWORD_MIN,
} from "../../components/ChangePasswordForm";
import { Button } from "../../components/ui/Button";
import { Field, FormError } from "../../components/ui/Field";
import { Input } from "../../components/ui/Input";
import { PageSpinner } from "../../components/ui/Spinner";
import { useToast } from "../../components/ui/Toast";
import { AuthLayout } from "./AuthLayout";

const NOT_USABLE: Record<
  Exclude<ResetLink["status"], "valid">,
  [string, string]
> = {
  used: [
    "Link already used",
    "This link has already been used to set a password.",
  ],
  expired: ["Link expired", "This link has expired."],
  invalid: [
    "Link not valid",
    "This link isn't valid. It may have been copied incompletely.",
  ],
};

export function ResetPassword() {
  const { token = "" } = useParams();
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [mismatch, setMismatch] = useState(false);
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const toast = useToast();

  const link = useQuery({
    queryKey: ["reset-link", token],
    queryFn: () => api<ResetLink>(`/auth/password/reset/${token}`),
    retry: false,
  });
  const reset = useMutation({
    mutationFn: () =>
      api<Me>(`/auth/password/reset/${token}`, {
        method: "POST",
        body: { password },
      }),
    onSuccess: (me) => {
      queryClient.clear();
      queryClient.setQueryData(keys.me, me);
      toast("Password set. You're signed in, and signed out everywhere else.");
      navigate("/projects", { replace: true });
    },
  });

  if (link.isPending) return <PageSpinner />;
  const state = link.data?.status ?? "invalid";
  if (state !== "valid") {
    const [title, text] = NOT_USABLE[state];
    return (
      <AuthLayout title={title}>
        <p className="text-sm text-muted">
          {text} Ask for a new one, or ask an administrator to send you one.
        </p>
        <div className="mt-6 flex gap-4 text-sm">
          <Link
            to="/forgot-password"
            className="font-medium text-brand hover:underline"
          >
            Get a new link
          </Link>
          <Link to="/login" className="font-medium text-brand hover:underline">
            Go to sign in
          </Link>
        </div>
      </AuthLayout>
    );
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    setMismatch(password !== confirm);
    if (password === confirm) reset.mutate();
  }

  return (
    <AuthLayout title="Set a new password" subtitle={`For ${link.data?.email}`}>
      <form onSubmit={submit} className="space-y-4">
        <FormError
          message={
            mismatch
              ? "The passwords don't match"
              : reset.error
                ? errorText(reset.error)
                : null
          }
        />
        <Field label="New password" htmlFor="password" hint={PASSWORD_HINT}>
          <Input
            id="password"
            type="password"
            required
            autoFocus
            minLength={PASSWORD_MIN}
            autoComplete="new-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </Field>
        <Field label="Confirm new password" htmlFor="confirm">
          <Input
            id="confirm"
            type="password"
            required
            autoComplete="new-password"
            value={confirm}
            onChange={(e) => setConfirm(e.target.value)}
          />
        </Field>
        <Button type="submit" className="w-full" loading={reset.isPending}>
          Set password and sign in
        </Button>
      </form>
    </AuthLayout>
  );
}
