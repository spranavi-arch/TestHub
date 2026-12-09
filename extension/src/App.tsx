import { LogOut, Plus } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import { api, errorMessage, setServer } from "./lib/api";
import { isSignedIn, SignedOut, signOut } from "./lib/auth";
import { loadSaved, save, SERVER } from "./lib/settings";
import type { Me, Project, ResultStatus } from "./lib/types";
import { Button, ErrorBox, inputClass, Spinner } from "./ui";
import { Connect } from "./views/Connect";
import { NewRun } from "./views/NewRun";
import { Runs } from "./views/Runs";
import { RunView } from "./views/RunView";
import { UpdateNotice } from "./views/UpdateNotice";

type View = { name: "runs" } | { name: "run"; runId: string } | { name: "new-run" };

export interface Session {
  server: string;
  me: Me;
  statuses: ResultStatus[];
  /** Call with any error: a SignedOut sends the person back to the sign-in screen. */
  handle: (e: unknown) => string;
}

export function App() {
  const [boot, setBoot] = useState<{ signedIn: boolean; projectId?: string } | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const restart = useCallback(async () => {
    const saved = await loadSaved();
    setServer(SERVER);
    setBoot({ signedIn: await isSignedIn(SERVER), projectId: saved.projectId });
  }, []);
  useEffect(() => {
    void restart();
  }, [restart]);

  // The update notice sits above every screen, signed in or not.
  return (
    <div className="flex h-full flex-col">
      <UpdateNotice />
      <div className="min-h-0 flex-1">{screen()}</div>
    </div>
  );

  function screen() {
    if (!boot) return <Spinner />;
    if (!boot.signedIn) {
      return (
        <Connect
          server={SERVER}
          notice={notice}
          onConnected={async () => {
            setNotice(null);
            await restart();
          }}
        />
      );
    }
    return (
      <SignedIn
        server={SERVER}
        initialProjectId={boot.projectId}
        onSignedOut={async (message) => {
          setNotice(message);
          await restart();
        }}
      />
    );
  }
}

function SignedIn({
  server,
  initialProjectId,
  onSignedOut,
}: {
  server: string;
  initialProjectId?: string;
  onSignedOut: (message: string | null) => void;
}) {
  const [base, setBase] = useState<{ me: Me; statuses: ResultStatus[]; projects: Project[] } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [projectId, setProjectId] = useState<string | undefined>(initialProjectId);
  const [view, setView] = useState<View>({ name: "runs" });
  const [attempt, setAttempt] = useState(0);

  const handle = useCallback(
    (e: unknown) => {
      if (e instanceof SignedOut) onSignedOut(e.message);
      return errorMessage(e);
    },
    [onSignedOut],
  );

  useEffect(() => {
    setError(null);
    Promise.all([api<Me>("/me"), api<ResultStatus[]>("/result-statuses"), api<Project[]>("/projects")]).then(
      ([me, statuses, projects]) => {
        setBase({ me, statuses: statuses.filter((s) => s.is_active).sort((a, b) => a.position - b.position), projects });
        setProjectId((current) => (current && projects.some((p) => p.id === current) ? current : projects[0]?.id));
      },
      (e) => setError(handle(e)),
    );
  }, [handle, attempt]);

  async function leave() {
    await signOut();
    onSignedOut(null);
  }

  if (error) {
    // Nothing loaded (for example the extension was turned off): never a dead end.
    return (
      <div className="space-y-3 p-3">
        <ErrorBox message={error} />
        <div className="flex gap-2">
          <Button size="sm" onClick={() => setAttempt((n) => n + 1)}>
            Try again
          </Button>
          <Button size="sm" variant="secondary" onClick={leave}>
            Sign out
          </Button>
        </div>
      </div>
    );
  }
  if (!base) return <Spinner label="Loading…" />;
  const session: Session = { server, me: base.me, statuses: base.statuses, handle };
  const project = base.projects.find((p) => p.id === projectId);
  const canCreateRun = !!project?.my_permissions.includes("test_run.edit");

  return (
    <div className="flex h-full flex-col">
      <header className="flex items-center gap-2 border-b border-border bg-surface px-3 py-2">
        <img src="icons/icon-32.png" alt="" className="size-5" />
        <select
          aria-label="Project"
          className={inputClass + " h-8 flex-1 py-0"}
          value={projectId ?? ""}
          onChange={(e) => {
            setProjectId(e.target.value);
            setView({ name: "runs" });
            void save({ projectId: e.target.value });
          }}
        >
          {base.projects.length === 0 && <option value="">No projects</option>}
          {base.projects.map((p) => (
            <option key={p.id} value={p.id}>
              {p.key} · {p.name}
            </option>
          ))}
        </select>
        <Button
          variant="ghost"
          size="sm"
          title={`Signed in as ${base.me.user.email}. Sign out`}
          aria-label="Sign out"
          onClick={leave}
        >
          <LogOut className="size-4" />
        </Button>
      </header>
      <main className="min-h-0 flex-1 overflow-y-auto">
        {!project ? (
          <p className="p-4 text-sm text-muted">You aren't a member of any project yet. Ask an administrator to add you.</p>
        ) : view.name === "run" ? (
          <RunView key={view.runId} session={session} project={project} runId={view.runId} onBack={() => setView({ name: "runs" })} />
        ) : view.name === "new-run" ? (
          <NewRun
            session={session}
            project={project}
            onCancel={() => setView({ name: "runs" })}
            onCreated={(runId) => setView({ name: "run", runId })}
          />
        ) : (
          <Runs
            key={project.id}
            session={session}
            project={project}
            onOpen={(runId) => setView({ name: "run", runId })}
            newRunButton={
              canCreateRun ? (
                <Button size="sm" onClick={() => setView({ name: "new-run" })}>
                  <Plus className="size-3.5" /> New run
                </Button>
              ) : null
            }
          />
        )}
      </main>
      <footer className="truncate border-t border-border bg-surface px-3 py-1 text-[11px] text-muted">
        {base.me.user.name} · {base.me.org.name} · {new URL(server).host}
      </footer>
    </div>
  );
}
