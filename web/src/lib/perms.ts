import type { Me } from "../api/types";

/** UI hint only: the API enforces every permission regardless. */
export function can(me: Me | undefined, projectId: string | undefined, permission: string): boolean {
  if (!me || !projectId) return false;
  if (me.user.is_admin) return true;
  return me.projects.find((p) => p.id === projectId)?.permissions.includes(permission) ?? false;
}
