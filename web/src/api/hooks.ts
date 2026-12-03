import { useQuery } from "@tanstack/react-query";

import { api } from "./client";
import type {
  Activity,
  AdminUser,
  DirectoryUser,
  Invite,
  Me,
  Member,
  PermissionCatalog,
  Project,
  Role,
} from "./types";

export const keys = {
  me: ["me"] as const,
  projects: ["projects"] as const,
  project: (id: string) => ["projects", id] as const,
  members: (id: string) => ["projects", id, "members"] as const,
  activity: (id: string) => ["projects", id, "activity"] as const,
  roles: ["roles"] as const,
  permissions: ["permissions"] as const,
  directory: ["users"] as const,
  adminUsers: ["admin", "users"] as const,
  invites: ["admin", "invites"] as const,
};

export const useMe = () => useQuery({ queryKey: keys.me, queryFn: () => api<Me>("/me"), retry: false, staleTime: 30_000 });

export const useProjects = () => useQuery({ queryKey: keys.projects, queryFn: () => api<Project[]>("/projects") });

export const useProject = (id: string) =>
  useQuery({ queryKey: keys.project(id), queryFn: () => api<Project>(`/projects/${id}`) });

export const useMembers = (id: string) =>
  useQuery({ queryKey: keys.members(id), queryFn: () => api<Member[]>(`/projects/${id}/members`) });

export const useActivity = (id: string) =>
  useQuery({ queryKey: keys.activity(id), queryFn: () => api<Activity[]>(`/projects/${id}/activity?limit=50`) });

export const useRoles = () => useQuery({ queryKey: keys.roles, queryFn: () => api<Role[]>("/roles") });

export const usePermissionCatalog = () =>
  useQuery({ queryKey: keys.permissions, queryFn: () => api<PermissionCatalog>("/permissions"), staleTime: Infinity });

export const useDirectory = () => useQuery({ queryKey: keys.directory, queryFn: () => api<DirectoryUser[]>("/users") });

export const useAdminUsers = () =>
  useQuery({ queryKey: keys.adminUsers, queryFn: () => api<AdminUser[]>("/admin/users") });

export const useInvites = () => useQuery({ queryKey: keys.invites, queryFn: () => api<Invite[]>("/admin/invites") });
