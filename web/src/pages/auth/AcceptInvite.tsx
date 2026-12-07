import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router";

import { api, errorText } from "../../api/client";
import { keys } from "../../api/hooks";
import type { InvitePublic, Me } from "../../api/types";
import {
  PASSWORD_HINT,
  PASSWORD_MIN,
} from "../../components/ChangePasswordForm";
import { Button } from "../../components/ui/Button";
import { Field, FormError } from "../../components/ui/Field";
import { Input } from "../../components/ui/Input";
import { PageSpinner } from "../../components/ui/Spinner";
import { APP_NAME } from "../../config";
import { AuthLayout } from "./AuthLayout";

export function AcceptInvite() {
  const { token = "" } = useParams();
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const queryClient = useQueryClient();
  const navigate = useNavigate();

  const invite = useQuery({
    queryKey: ["invite", token],
    queryFn: () => api<InvitePublic>(`/invites/${token}`),
    retry: false,
  });

  const accept = useMutation({
    mutationFn: () =>
      api<Me>(`/invites/${token}/accept`, {
        method: "POST",
        body: { name, password },
      }),
    onSuccess: (me) => {
      queryClient.clear();
      queryClient.setQueryData(keys.me, me);
      navigate("/projects", { replace: true });
    },
  });

  if (invite.isPending) return <PageSpinner />;

  if (invite.error || !invite.data) {
    return (
      <AuthLayout title="Invitation not valid">
        <p className="text-sm text-muted">
          {errorText(invite.error)}. Ask your administrator to send a new
          invitation.
        </p>
        <Link
          to="/login"
          className="mt-6 inline-block text-sm font-medium text-brand hover:underline"
        >
          Go to sign in
        </Link>
      </AuthLayout>
    );
  }

  const info = invite.data;
  if (info.status !== "pending") {
    return (
      <AuthLayout
        title={
          info.status === "accepted"
            ? "Invitation already used"
            : "Invitation expired"
        }
      >
        <p className="text-sm text-muted">
          {info.status === "accepted"
            ? "This invitation has already been accepted. Sign in with your email and password."
            : "This invitation has expired. Ask your administrator to send a new one."}
        </p>
        <Link
          to="/login"
          className="mt-6 inline-block text-sm font-medium text-brand hover:underline"
        >
          Go to sign in
        </Link>
      </AuthLayout>
    );
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    accept.mutate();
  }

  return (
    <AuthLayout
      title={`Join ${info.org_name}`}
      subtitle={`${info.invited_by ?? "An administrator"} invited you to ${APP_NAME}. Set up your account to continue.`}
    >
      <form onSubmit={submit} className="space-y-4">
        <FormError message={accept.error ? errorText(accept.error) : null} />
        <Field label="Email" htmlFor="email">
          <Input id="email" value={info.email} disabled readOnly />
        </Field>
        <Field label="Your name" htmlFor="name">
          <Input
            id="name"
            required
            autoFocus
            maxLength={120}
            autoComplete="name"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        </Field>
        <Field label="Password" htmlFor="password" hint={PASSWORD_HINT}>
          <Input
            id="password"
            type="password"
            required
            minLength={PASSWORD_MIN}
            autoComplete="new-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </Field>
        <Button type="submit" className="w-full" loading={accept.isPending}>
          Accept invitation
        </Button>
      </form>
    </AuthLayout>
  );
}
