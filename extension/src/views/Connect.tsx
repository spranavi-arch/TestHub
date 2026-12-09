import { useState, type FormEvent } from "react";

import { errorMessage } from "../lib/api";
import { signIn } from "../lib/auth";
import { Button, ErrorBox, Note } from "../ui";

/** First screen: one button that opens TestHub's own sign-in and consent page. The address is built in. */
export function Connect({
  server,
  notice,
  onConnected,
}: {
  server: string;
  notice: string | null;
  onConnected: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      await signIn(server);
      onConnected();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex h-full flex-col justify-center px-5">
      <div className="mb-5 flex items-center gap-2">
        <img src="icons/icon-48.png" alt="" className="size-8" />
        <h1 className="text-lg font-semibold">TestHub</h1>
      </div>
      <p className="mb-4 text-sm text-muted">
        Record results and screenshots next to the app you are testing. Sign in once with your TestHub account.
      </p>
      <form onSubmit={submit} className="space-y-3">
        {notice && <Note>{notice}</Note>}
        {error && <ErrorBox message={error} />}
        <Button type="submit" className="w-full" loading={busy} autoFocus>
          Sign in
        </Button>
        <p className="text-xs text-muted">
          A TestHub window opens: sign in there and click Allow. The extension then records results as you, with your
          role&apos;s permissions.
        </p>
        <p className="text-center text-xs text-muted">{new URL(server).host}</p>
      </form>
    </div>
  );
}
