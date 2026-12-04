import { Settings, Users } from "lucide-react";
import { useState } from "react";
import { useParams } from "react-router";

import { ApiError, errorText } from "../../api/client";
import { useMe, useProject } from "../../api/hooks";
import { Badge } from "../../components/ui/Badge";
import { Button } from "../../components/ui/Button";
import { EmptyState } from "../../components/ui/EmptyState";
import { FormError } from "../../components/ui/Field";
import { PageSpinner } from "../../components/ui/Spinner";
import { PageHeader } from "../PageHeader";
import { ProjectDashboardView } from "./Dashboard";
import { ProjectSettingsDrawer } from "./ProjectSettingsDrawer";

export function ProjectHome() {
  const { projectId = "" } = useParams();
  const { data: me } = useMe();
  const project = useProject(projectId);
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
  if (project.error || !project.data)
    return <FormError message={errorText(project.error)} />;

  const p = project.data;
  const canEdit = p.my_permissions.includes("project.edit");

  return (
    <div className="mx-auto max-w-6xl">
      <PageHeader
        crumbs={[
          { label: "Projects", to: "/projects" },
          { label: `${p.number}. ${p.name}` },
        ]}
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

      <ProjectDashboardView projectId={projectId} me={me} />

      {canEdit && (
        <ProjectSettingsDrawer
          project={p}
          open={settingsOpen}
          onOpenChange={setSettingsOpen}
        />
      )}
    </div>
  );
}
