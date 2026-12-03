import { FolderKanban, Plus } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";

import { errorText } from "../api/client";
import { useMe, useProjects } from "../api/hooks";
import { CreateProjectModal } from "../components/CreateProjectModal";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { EmptyState } from "../components/ui/EmptyState";
import { FormError } from "../components/ui/Field";
import { PageSpinner } from "../components/ui/Spinner";
import { Table, TD, TH, THead, TR } from "../components/ui/Table";
import { formatDate } from "../lib/format";
import { GettingStarted } from "./onboarding/GettingStarted";
import { PageHeader } from "./PageHeader";

export function Projects() {
  const { data: me } = useMe();
  const { data: projects, isPending, error } = useProjects();
  const [createOpen, setCreateOpen] = useState(false);
  const isAdmin = me?.user.is_admin ?? false;

  const createButton = isAdmin && (
    <Button onClick={() => setCreateOpen(true)}>
      <Plus className="size-4" /> New project
    </Button>
  );

  return (
    <div className="mx-auto max-w-6xl">
      <PageHeader title="Projects" actions={createButton} />
      {isAdmin && !isPending && (
        <GettingStarted
          projects={projects ?? []}
          onCreateProject={() => setCreateOpen(true)}
        />
      )}
      {isPending ? (
        <PageSpinner />
      ) : error ? (
        <FormError message={errorText(error)} />
      ) : projects.length === 0 ? (
        <EmptyState
          icon={FolderKanban}
          title={isAdmin ? "Create your first project" : "No projects yet"}
          text={
            isAdmin
              ? "Projects group your test suites, runs and the people who work on them."
              : "You haven't been added to a project yet. Ask an administrator to add you."
          }
          action={createButton}
        />
      ) : (
        <Table>
          <THead>
            <tr>
              <TH className="w-16">#</TH>
              <TH>Name</TH>
              <TH>Key</TH>
              <TH className="text-right">Members</TH>
              <TH>Created</TH>
            </tr>
          </THead>
          <tbody>
            {projects.map((p) => (
              <TR key={p.id} className="hover:bg-surface-2">
                <TD className="text-muted tabular-nums">{p.number}</TD>
                <TD>
                  <Link
                    to={`/projects/${p.id}`}
                    className="font-medium text-brand hover:underline"
                  >
                    {p.name}
                  </Link>
                  {p.description && (
                    <p className="mt-0.5 line-clamp-1 text-xs text-muted">
                      {p.description}
                    </p>
                  )}
                </TD>
                <TD>
                  <Badge>{p.key}</Badge>
                </TD>
                <TD className="text-right tabular-nums">{p.member_count}</TD>
                <TD className="text-muted">
                  {formatDate(p.created_at, me?.user.timezone)}
                </TD>
              </TR>
            ))}
          </tbody>
        </Table>
      )}
      <CreateProjectModal open={createOpen} onOpenChange={setCreateOpen} />
    </div>
  );
}
