import { Download, X } from "lucide-react";
import { useEffect, useState } from "react";

import { SERVER } from "../lib/settings";

const HOUR = 60 * 60 * 1000;

/** Which build TestHub offers for download (null: none, or TestHub can't be reached). */
async function offered(): Promise<{ version: string; build: string } | null> {
  try {
    const r = await fetch(`${SERVER}/api/v1/extension/latest`);
    return r.ok ? await r.json() : null;
  } catch {
    return null; // offline: the rest of the panel says so
  }
}

/**
 * An unpacked extension never updates itself. When TestHub offers a different build than this
 * one, say so and send the person to Profile › Browser extension. Checked on open and hourly.
 */
export function UpdateNotice() {
  const [version, setVersion] = useState<string | null>(null);
  const [dismissed, setDismissed] = useState(false);

  useEffect(() => {
    const check = () =>
      void offered().then((latest) => setVersion(latest && latest.build !== __BUILD_ID__ ? latest.version : null));
    check();
    const timer = setInterval(check, HOUR);
    return () => clearInterval(timer);
  }, []);

  if (!version || dismissed) return null;
  return (
    <div role="status" className="flex items-start gap-2 border-b border-border bg-brand/10 px-3 py-2 text-xs">
      <Download className="mt-0.5 size-3.5 shrink-0 text-brand" />
      <p className="flex-1">
        <span className="font-medium">A new version of the extension is available.</span>{" "}
        <a
          href={`${SERVER}/profile#browser-extension`}
          target="_blank"
          rel="noreferrer"
          className="font-medium text-brand underline"
        >
          Download it
        </a>
        , unzip it over the same folder, then click reload on TestHub in chrome://extensions. You stay signed in.
      </p>
      <button
        type="button"
        aria-label="Remind me later"
        title="Remind me later"
        className="text-muted hover:text-fg"
        onClick={() => setDismissed(true)}
      >
        <X className="size-3.5" />
      </button>
    </div>
  );
}
