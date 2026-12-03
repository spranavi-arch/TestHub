import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router";

import { api, errorText } from "../../api/client";
import { keys } from "../../api/hooks";
import type { Me } from "../../api/types";
import { Button } from "../../components/ui/Button";
import { Field, FormError } from "../../components/ui/Field";
import { Input } from "../../components/ui/Input";
import { APP_NAME } from "../../config";
import { AuthLayout } from "./AuthLayout";

export function Signup() {
  const [form, setForm] = useState({
    org_name: "",
    name: "",
    email: "",
    password: "",
  });
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const set =
    (field: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) =>
      setForm((f) => ({ ...f, [field]: e.target.value }));

  const signup = useMutation({
    mutationFn: () => api<Me>("/auth/signup", { method: "POST", body: form }),
    onSuccess: (me) => {
      queryClient.setQueryData(keys.me, me);
      navigate("/welcome", { replace: true });
    },
  });

  function submit(e: FormEvent) {
    e.preventDefault();
    signup.mutate();
  }

  return (
    <AuthLayout
      title={`Create your ${APP_NAME} organization`}
      subtitle={
        <>
          Already have an account?{" "}
          <Link to="/login" className="font-medium text-brand hover:underline">
            Sign in
          </Link>
        </>
      }
    >
      <form onSubmit={submit} className="space-y-4">
        <FormError message={signup.error ? errorText(signup.error) : null} />
        <Field label="Organization name" htmlFor="org">
          <Input
            id="org"
            required
            autoFocus
            maxLength={120}
            value={form.org_name}
            onChange={set("org_name")}
            placeholder="Acme QA"
          />
        </Field>
        <Field label="Your name" htmlFor="name">
          <Input
            id="name"
            required
            maxLength={120}
            autoComplete="name"
            value={form.name}
            onChange={set("name")}
          />
        </Field>
        <Field label="Work email" htmlFor="email">
          <Input
            id="email"
            type="email"
            required
            autoComplete="email"
            value={form.email}
            onChange={set("email")}
          />
        </Field>
        <Field
          label="Password"
          htmlFor="password"
          hint="At least 8 characters."
        >
          <Input
            id="password"
            type="password"
            required
            minLength={8}
            autoComplete="new-password"
            value={form.password}
            onChange={set("password")}
          />
        </Field>
        <Button type="submit" className="w-full" loading={signup.isPending}>
          Create organization
        </Button>
        <p className="text-center text-xs text-muted">
          You'll be the administrator of this organization.
        </p>
      </form>
    </AuthLayout>
  );
}
