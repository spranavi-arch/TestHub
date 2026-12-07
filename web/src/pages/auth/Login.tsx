import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link, useLocation, useNavigate } from "react-router";

import { api, errorText } from "../../api/client";
import { keys } from "../../api/hooks";
import type { Me } from "../../api/types";
import { Button } from "../../components/ui/Button";
import { Field, FormError } from "../../components/ui/Field";
import { Input } from "../../components/ui/Input";
import { AuthLayout } from "./AuthLayout";

export function Login() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const from =
    (useLocation().state as { from?: string } | null)?.from ?? "/projects";

  const login = useMutation({
    mutationFn: () =>
      api<Me>("/auth/login", { method: "POST", body: { email, password } }),
    onSuccess: (me) => {
      queryClient.setQueryData(keys.me, me);
      navigate(from, { replace: true });
    },
  });

  function submit(e: FormEvent) {
    e.preventDefault();
    login.mutate();
  }

  return (
    <AuthLayout
      title="Sign in"
      subtitle="New here? Ask an administrator to invite you: the invitation email has a link to set up your account."
    >
      <form onSubmit={submit} className="space-y-4">
        <FormError message={login.error ? errorText(login.error) : null} />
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
        <Field label="Password" htmlFor="password">
          <Input
            id="password"
            type="password"
            autoComplete="current-password"
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </Field>
        <Button type="submit" className="w-full" loading={login.isPending}>
          Sign in
        </Button>
        <p className="text-center text-sm">
          <Link
            to="/forgot-password"
            className="font-medium text-brand hover:underline"
          >
            Forgot password?
          </Link>
        </p>
      </form>
    </AuthLayout>
  );
}
