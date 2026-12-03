import { Activity as ActivityIcon, Settings, Users } from "lucide-react";
import { useState } from "react";
import { useParams } from "react-router";

import { ApiError, errorText } from "../../api/client";
import { useActivity, useMe, useMembers, useProject } from "../../api/hooks";
import { Avatar, Badge } from "../../components/ui/Badge";
import { Button } from "../../components/ui/Button";
import { EmptyState } from "../../components/ui/EmptyState";
import { FormError } from "../../components/ui/Field";
import { PageSpinner } from "../../components/ui/Spinner";
import { formatDateTime, timeAgo } from "../../lib/format";
import { PageHeader } from "../PageHeader";
import { describeActivity } from "./activityText";
import { ProjectSettingsDrawer } from "./ProjectSettingsDrawer";

function Card({ title, icon: Icon, children }: { title: string; icon: typeof Users; children: React.ReactNode }) {
  return (
    <section className="rounded-lg border border-border bg-surface">
      <h2 className="flex items-center gap-2 border-b border-border px-5 py-3 text-sm font-semibold">
        <Icon className="size-4 text-muted" /> {title}
      </h2>
      <div className="p-5">{children}</div>
    </section>
  );
}

export function ProjectHome() {
  const { projectId = "" } = useParams();
  const { data: me } = useMe();
  const project = useProject(projectId);
  const members = useMembers(projectId);
  const activity = useActivity(projectId);
  const [settingsOpen, setSettingsOpen] = useState(false);

  if (project.isPending) return <PageSpinner />;
  if (project.error instanceof ApiError && project.error.status === 404) {
    return (
      <EmptyState
        icon={Users}
        title="Project not found"
        text="It may have been deleted, or you don't have access to it."
      />
    );
  }
  if (project.error || !project.data) return <FormError message={errorText(project.error)} />;

  const p = project.data;
  const canEdit = p.my_permissions.includes("project.edit");
  const tz = me?.user.timezone;

  return (
    <div className="mx-auto max-w-6xl">
      <PageHeader
        crumbs={[{ label: "Projects", to: "/projects" }, { label: `${p.number}. ${p.name}` }]}
        title={
          <span className="flex items-center gap-3">
            {p.name} <Badge>{p.key}</Badge>
          </span>
        }
        subtitle={p.description || undefined}
        actions={
          canEdit && (
            <Button variant="secondary" onClick={() => setSettingsOpen(true)}>
              <Settings className="size-4" /> Project settings
            </Button>
          )
        }
      />

      <div className="grid gap-6 lg:grid-cols-[1fr_2fr]">
        <Card title={`Members (${members.data?.length ?? 0})`} icon={Users}>
          {members.isPending ? (
            <PageSpinner />
          ) : members.data?.length ? (
            <ul className="space-y-3">
              {members.data.map((m) => (
                <li key={m.user_id} className="flex items-center gap-3">
                  <Avatar initials={m.initials} />
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-medium">
                      {m.name} {!m.is_active && <span className="text-xs text-muted">(deactivated)</span>}
                    </p>
                    <p className="truncate text-xs text-muted">{m.email}</p>
                  </div>
                  <Badge tone="brand">{m.role_name}</Badge>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm text-muted">
              No members yet. {canEdit ? "Add people in Project settings." : ""} Administrators can always open this
              project.
            </p>
          )}
        </Card>

        <Card title="Activity" icon={ActivityIcon}>
          {activity.isPending ? (
            <PageSpinner />
          ) : activity.data?.length ? (
            <ol className="space-y-4">
              {activity.data.map((a) => (
                <li key={a.id} className="flex gap-3 text-sm">
                  <span className="mt-1.5 size-2 shrink-0 rounded-full bg-brand" aria-hidden />
                  <div>
                    <p>
                      <span className="font-medium">{a.actor_name ?? "Someone"}</span> {describeActivity(a)}
                    </p>
                    <p className="text-xs text-muted" title={formatDateTime(a.at, tz)}>
                      {timeAgo(a.at)}
                    </p>
                  </div>
                </li>
              ))}
            </ol>
          ) : (
            <p className="text-sm text-muted">No activity yet.</p>
          )}
        </Card>
      </div>

      {canEdit && <ProjectSettingsDrawer project={p} open={settingsOpen} onOpenChange={setSettingsOpen} />}
    </div>
  );
}
