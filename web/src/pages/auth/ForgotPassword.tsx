import { useMutation } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link } from "react-router";

import { api, errorText } from "../../api/client";
import { Button } from "../../components/ui/Button";
import { Field, FormError } from "../../components/ui/Field";
import { Input } from "../../components/ui/Input";
import { AuthLayout } from "./AuthLayout";

export function ForgotPassword() {
  const [email, setEmail] = useState("");
  const send = useMutation({
    mutationFn: () =>
      api<{ detail: string }>("/auth/password/forgot", {
        method: "POST",
        body: { email },
      }),
  });

  function submit(e: FormEvent) {
    e.preventDefault();
    send.mutate();
  }

  const back = (
    <Link to="/login" className="font-medium text-brand hover:underline">
      Back to sign in
    </Link>
  );

  if (send.isSuccess) {
    return (
      <AuthLayout title="Check your email">
        <p className="text-sm text-muted">
          If <b className="text-fg">{email}</b> has an account, we've sent it a
          link to set a new password. The link works once, for 1 hour.
        </p>
        <p className="mt-3 text-sm text-muted">
          No email after a few minutes? Check your junk folder, or ask an
          administrator to send you a reset link.
        </p>
        <p className="mt-6 text-sm">{back}</p>
      </AuthLayout>
    );
  }

  return (
    <AuthLayout
      title="Reset your password"
      subtitle="Enter the email you sign in with. We'll send you a link to set a new password."
    >
      <form onSubmit={submit} className="space-y-4">
        <FormError message={send.error ? errorText(send.error) : null} />
        <Field label="Email" htmlFor="email">
          <Input
            id="email"
            type="email"
            autoComplete="email"
            required
            autoFocus
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
        </Field>
        <Button type="submit" className="w-full" loading={send.isPending}>
          Send reset link
        </Button>
        <p className="text-center text-sm">{back}</p>
      </form>
    </AuthLayout>
  );
}
