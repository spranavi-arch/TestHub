import { useLocation, useNavigate } from "react-router";

import { useMe } from "../../api/hooks";
import { ChangePasswordForm } from "../../components/ChangePasswordForm";
import { AuthLayout } from "./AuthLayout";

/** Shown before anything else when a password must be changed: a built-in admin's first
 * sign-in, or after its password was reset on the server. */
export function ChangePassword() {
  const { data: me } = useMe();
  const navigate = useNavigate();
  // Where the person was going (e.g. an app connection waiting for approval).
  const from = (useLocation().state as { from?: string } | null)?.from;
  const builtin = me?.user.is_builtin;
  return (
    <AuthLayout
      title="Choose a new password"
      subtitle={
        builtin
          ? `${me?.user.email} is a shared administrator login. Set a password only your team knows before you continue.`
          : "Your password was reset. Set a new one before you continue."
      }
    >
      <ChangePasswordForm
        className="space-y-4"
        submitLabel="Save and continue"
        onDone={() =>
          navigate(from ?? (builtin ? "/welcome" : "/projects"), {
            replace: true,
          })
        }
      />
    </AuthLayout>
  );
}
