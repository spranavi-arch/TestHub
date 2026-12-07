import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { api, errorText } from "../api/client";
import { keys } from "../api/hooks";
import { Button } from "./ui/Button";
import { Field, FormError } from "./ui/Field";
import { Input } from "./ui/Input";

/** The password rules (5A), checked again by the API. */
export const PASSWORD_MIN = 10;
export const PASSWORD_HINT =
  "At least 10 characters, not a common password, and not your email name.";

/** Current password, new password and confirmation. Used by Profile and the first-sign-in page. */
export function ChangePasswordForm({
  onDone,
  submitLabel = "Change password",
  className = "max-w-sm space-y-4",
}: {
  onDone: () => void;
  submitLabel?: string;
  className?: string;
}) {
  const queryClient = useQueryClient();
  const [pw, setPw] = useState({ current: "", next: "", confirm: "" });
  const [mismatch, setMismatch] = useState(false);
  const change = useMutation({
    mutationFn: () =>
      api("/me/password", {
        method: "POST",
        body: { current_password: pw.current, new_password: pw.next },
      }),
    onSuccess: async () => {
      setPw({ current: "", next: "", confirm: "" });
      await queryClient.invalidateQueries({ queryKey: keys.me });
      onDone();
    },
  });

  function submit(e: FormEvent) {
    e.preventDefault();
    setMismatch(pw.next !== pw.confirm);
    if (pw.next === pw.confirm) change.mutate();
  }

  return (
    <form onSubmit={submit} className={className}>
      <FormError
        message={
          mismatch
            ? "The new passwords don't match"
            : change.error
              ? errorText(change.error)
              : null
        }
      />
      <Field label="Current password" htmlFor="pw-current">
        <Input
          id="pw-current"
          type="password"
          required
          autoComplete="current-password"
          value={pw.current}
          onChange={(e) => setPw({ ...pw, current: e.target.value })}
        />
      </Field>
      <Field label="New password" htmlFor="pw-new" hint={PASSWORD_HINT}>
        <Input
          id="pw-new"
          type="password"
          required
          minLength={PASSWORD_MIN}
          autoComplete="new-password"
          value={pw.next}
          onChange={(e) => setPw({ ...pw, next: e.target.value })}
        />
      </Field>
      <Field label="Confirm new password" htmlFor="pw-confirm">
        <Input
          id="pw-confirm"
          type="password"
          required
          autoComplete="new-password"
          value={pw.confirm}
          onChange={(e) => setPw({ ...pw, confirm: e.target.value })}
        />
      </Field>
      <Button type="submit" loading={change.isPending}>
        {submitLabel}
      </Button>
    </form>
  );
}
