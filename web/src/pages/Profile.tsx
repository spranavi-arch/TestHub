import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState, type FormEvent } from "react";

import { api, errorText } from "../api/client";
import { keys, useMe, useNotificationPrefs } from "../api/hooks";
import type { EmailPreference, Theme, User } from "../api/types";
import { ChangePasswordForm } from "../components/ChangePasswordForm";
import { Button } from "../components/ui/Button";
import { Field, FormError } from "../components/ui/Field";
import { Checkbox, Input, Select } from "../components/ui/Input";
import { useToast } from "../components/ui/Toast";
import { applyTheme } from "../lib/theme";
import { ApiTokens } from "./ApiTokens";
import { BrowserExtension, ConnectedApps } from "./ConnectedApps";
import { PageHeader } from "./PageHeader";

function Section({
  title,
  id,
  children,
}: {
  title: string;
  id?: string;
  children: React.ReactNode;
}) {
  return (
    <section
      id={id}
      className="scroll-mt-4 rounded-lg border border-border bg-surface p-6"
    >
      <h2 className="mb-5 text-base font-semibold">{title}</h2>
      {children}
    </section>
  );
}

export function Profile() {
  const { data: me } = useMe();
  const queryClient = useQueryClient();
  const toast = useToast();
  const timezones = useMemo(
    () => Intl.supportedValuesOf?.("timeZone") ?? ["UTC"],
    [],
  );

  const [form, setForm] = useState({
    name: "",
    initials: "",
    timezone: "UTC",
    theme: "system" as Theme,
  });
  useEffect(() => {
    if (me)
      setForm({
        name: me.user.name,
        initials: me.user.initials,
        timezone: me.user.timezone,
        theme: me.user.theme,
      });
  }, [me]);

  const save = useMutation({
    mutationFn: () => api<User>("/me", { method: "PATCH", body: form }),
    onSuccess: (user) => {
      applyTheme(user.theme);
      queryClient.invalidateQueries({ queryKey: keys.me });
      toast("Profile saved");
    },
  });

  function submitProfile(e: FormEvent) {
    e.preventDefault();
    save.mutate();
  }

  // The extension's "new version" notice links to #browser-extension: scroll there once loaded.
  useEffect(() => {
    if (me && window.location.hash) {
      document.getElementById(window.location.hash.slice(1))?.scrollIntoView();
    }
  }, [me]);

  if (!me) return null;

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <PageHeader
        title="Profile"
        subtitle={`${me.user.email} · ${me.org.name}`}
      />

      <Section title="Your details">
        <form onSubmit={submitProfile} className="grid gap-4 sm:grid-cols-2">
          <div className="sm:col-span-2">
            <FormError message={save.error ? errorText(save.error) : null} />
          </div>
          <Field label="Name" htmlFor="p-name">
            <Input
              id="p-name"
              required
              maxLength={120}
              value={form.name}
              onChange={(e) => setForm({ ...form, name: e.target.value })}
            />
          </Field>
          <Field
            label="Initials"
            htmlFor="p-initials"
            hint="Shown on avatars and assignment columns."
          >
            <Input
              id="p-initials"
              required
              maxLength={3}
              className="uppercase"
              value={form.initials}
              onChange={(e) =>
                setForm({ ...form, initials: e.target.value.toUpperCase() })
              }
            />
          </Field>
          <Field label="Time zone" htmlFor="p-tz">
            <Select
              id="p-tz"
              value={form.timezone}
              onChange={(e) => setForm({ ...form, timezone: e.target.value })}
            >
              {timezones.map((tz) => (
                <option key={tz} value={tz}>
                  {tz}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="Theme" htmlFor="p-theme">
            <Select
              id="p-theme"
              value={form.theme}
              onChange={(e) =>
                setForm({ ...form, theme: e.target.value as Theme })
              }
            >
              <option value="system">Match system</option>
              <option value="light">Light</option>
              <option value="dark">Dark</option>
            </Select>
          </Field>
          <div className="sm:col-span-2">
            <Button type="submit" loading={save.isPending}>
              Save profile
            </Button>
          </div>
        </form>
      </Section>

      <Section title="Change password">
        <ChangePasswordForm
          onDone={() =>
            toast("Password changed. Other devices were signed out.")
          }
        />
      </Section>
      <Section title="Email notifications">
        <EmailPreferences />
      </Section>
      <Section title="API tokens">
        <ApiTokens />
      </Section>
      <Section title="Connected apps">
        <ConnectedApps />
      </Section>
      <Section title="Browser extension" id="browser-extension">
        <BrowserExtension />
      </Section>
    </div>
  );
}

/** Which notifications also arrive by email. The bell always shows them all. */
function EmailPreferences() {
  const { data: prefs } = useNotificationPrefs();
  const queryClient = useQueryClient();
  const toast = useToast();
  const save = useMutation({
    mutationFn: (email: Record<string, boolean>) =>
      api<EmailPreference[]>("/me/notification-preferences", {
        method: "PUT",
        body: { email },
      }),
    // Show the change straight away; put it back if saving fails.
    onMutate: (email) => {
      const before = queryClient.getQueryData<EmailPreference[]>(
        keys.notificationPrefs,
      );
      queryClient.setQueryData<EmailPreference[]>(keys.notificationPrefs, (p) =>
        p?.map((x) => (x.kind in email ? { ...x, email: email[x.kind] } : x)),
      );
      return { before };
    },
    onSuccess: (saved) => {
      queryClient.setQueryData(keys.notificationPrefs, saved);
      toast("Email settings saved");
    },
    onError: (e, _email, context) => {
      queryClient.setQueryData(keys.notificationPrefs, context?.before);
      toast(errorText(e), "error");
    },
  });
  if (!prefs) return null;
  return (
    <fieldset className="space-y-3">
      <legend className="mb-3 text-sm text-muted">
        Send me an email when:
      </legend>
      {prefs.map((p) => (
        <label key={p.kind} className="flex items-center gap-2 text-sm">
          <Checkbox
            checked={p.email}
            onChange={(e) => save.mutate({ [p.kind]: e.target.checked })}
          />
          {p.label}
        </label>
      ))}
      <p className="text-xs text-muted">
        You always see notifications under the bell at the top of the page.
      </p>
    </fieldset>
  );
}
