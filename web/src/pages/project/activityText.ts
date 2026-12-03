import type { Activity } from "../../api/types";

const FIELD_LABELS: Record<string, string> = { name: "name", key: "key", description: "description" };

/** Plain-language sentence for an activity event, without the actor's name. */
export function describeActivity(a: Activity): string {
  const d = a.diff as Record<string, unknown>;
  const str = (v: unknown) => (typeof v === "string" ? v : "");
  switch (a.action) {
    case "project.created":
      return "created the project";
    case "project.updated": {
      const fields = Object.keys(d).map((k) => FIELD_LABELS[k] ?? k);
      return `updated the project ${fields.join(", ")}`;
    }
    case "project.deleted":
      return "deleted the project";
    case "member.added":
      return d.via === "invitation"
        ? `joined the project as ${str(d.role)}`
        : `added ${str(d.user)} as ${str(d.role)}`;
    case "member.removed":
      return `removed ${str(d.user)} from the project`;
    case "member.role_changed": {
      const role = d.role as { from?: string; to?: string } | undefined;
      return `changed ${str(d.user)}'s role from ${role?.from ?? "?"} to ${role?.to ?? "?"}`;
    }
    case "invite.created":
      return `invited ${str(d.email)} as ${str(d.role)}`;
    default:
      return a.action;
  }
}
