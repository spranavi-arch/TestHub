import { keepPreviousData, useQuery } from "@tanstack/react-query";

import { api } from "./client";
import type {
  Activity,
  AttachmentInfo,
  AdminUser,
  CaseDetail,
  CasePage,
  CaseType,
  DirectoryUser,
  Invite,
  Me,
  Member,
  PermissionCatalog,
  Project,
  Role,
  Suite,
  VersionDetail,
  VersionSummary,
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
  suites: (projectId: string) => ["projects", projectId, "suites"] as const,
  cases: (projectId: string) => ["projects", projectId, "cases"] as const,
  caseList: (projectId: string, params: Record<string, unknown>) => ["projects", projectId, "cases", params] as const,
  testCase: (id: string) => ["cases", id] as const,
  versions: (id: string) => ["cases", id, "versions"] as const,
  version: (id: string, n: number) => ["cases", id, "versions", n] as const,
  caseTypes: ["case-types"] as const,
  attachments: (ownerType: string, ownerId: string) => ["attachments", ownerType, ownerId] as const,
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

export const useSuites = (projectId: string) =>
  useQuery({ queryKey: keys.suites(projectId), queryFn: () => api<Suite[]>(`/projects/${projectId}/suites`) });

export interface CaseQuery {
  suite_id?: string;
  section_id?: string;
  q?: string;
  priority?: string[];
  type_id?: string[];
  offset?: number;
}

export function caseQueryString(params: CaseQuery & { limit?: number }): string {
  const search = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === "" || v === null) continue;
    if (Array.isArray(v)) v.forEach((item) => search.append(k, String(item)));
    else search.set(k, String(v));
  }
  const s = search.toString();
  return s ? `?${s}` : "";
}

export const useCases = (projectId: string, params: CaseQuery) =>
  useQuery({
    queryKey: keys.caseList(projectId, params as Record<string, unknown>),
    queryFn: () => api<CasePage>(`/projects/${projectId}/cases${caseQueryString({ ...params, limit: 200 })}`),
    placeholderData: keepPreviousData,
  });

export const useCase = (id: string | null) =>
  useQuery({ queryKey: keys.testCase(id ?? ""), queryFn: () => api<CaseDetail>(`/cases/${id}`), enabled: !!id });

export const useVersions = (id: string | null) =>
  useQuery({
    queryKey: keys.versions(id ?? ""),
    queryFn: () => api<VersionSummary[]>(`/cases/${id}/versions`),
    enabled: !!id,
  });

export const useVersion = (id: string, n: number | null) =>
  useQuery({
    queryKey: keys.version(id, n ?? 0),
    queryFn: () => api<VersionDetail>(`/cases/${id}/versions/${n}`),
    enabled: n !== null,
    staleTime: Infinity, // versions never change
  });

export const useCaseTypes = () =>
  useQuery({ queryKey: keys.caseTypes, queryFn: () => api<CaseType[]>("/case-types"), staleTime: 5 * 60_000 });

export const useAttachments = (ownerType: string, ownerId: string | null) =>
  useQuery({
    queryKey: keys.attachments(ownerType, ownerId ?? ""),
    queryFn: () => api<AttachmentInfo[]>(`/attachments?owner_type=${ownerType}&owner_id=${ownerId}`),
    enabled: !!ownerId,
  });
