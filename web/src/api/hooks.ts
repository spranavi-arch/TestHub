import {
  keepPreviousData,
  useInfiniteQuery,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { useEffect, useMemo } from "react";

import { api } from "./client";
import type {
  AdminApiToken,
  AdminConnection,
  ApiTokenInfo,
  Connection,
  TokenPolicy,
  ProjectPerson,
  SearchResult,
  Activity,
  ExecutionMatrix,
  ProjectDashboard,
  BinItem,
  Comment,
  CommentOwner,
  EmailPreference,
  NotificationList,
  AttachmentInfo,
  Assignee,
  MyWork,
  Onboarding,
  OrgSettings,
  Overview,
  RunDashboard,
  ResultStatus,
  Run,
  RunCaseDetail,
  RunCasePage,
  AdminUser,
  CaseDetail,
  CasePage,
  CaseType,
  CaseTypeAdmin,
  CustomField,
  FieldEntity,
  IssueDetail,
  IssuePage,
  Plan,
  PlanDetail,
  Requirement,
  RequirementDetail,
  FieldSet,
  ImportMapping,
  Job,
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
  people: (id: string) => ["projects", id, "people"] as const,
  activity: (id: string) => ["projects", id, "activity"] as const,
  roles: ["roles"] as const,
  permissions: ["permissions"] as const,
  directory: ["users"] as const,
  adminUsers: ["admin", "users"] as const,
  invites: ["admin", "invites"] as const,
  suites: (projectId: string) => ["projects", projectId, "suites"] as const,
  cases: (projectId: string) => ["projects", projectId, "cases"] as const,
  caseList: (projectId: string, params: Record<string, unknown>) =>
    ["projects", projectId, "cases", params] as const,
  testCase: (id: string) => ["cases", id] as const,
  versions: (id: string) => ["cases", id, "versions"] as const,
  version: (id: string, n: number) => ["cases", id, "versions", n] as const,
  caseTypes: ["case-types"] as const,
  attachments: (ownerType: string, ownerId: string) =>
    ["attachments", ownerType, ownerId] as const,
  statuses: ["result-statuses"] as const,
  orgSettings: ["admin", "settings"] as const,
  runs: (projectId: string) => ["projects", projectId, "runs"] as const,
  run: (id: string) => ["runs", id] as const,
  runCases: (id: string) => ["runs", id, "cases"] as const,
  runCaseList: (id: string, params: Record<string, unknown>) =>
    ["runs", id, "cases", params] as const,
  runCase: (id: string) => ["run-cases", id] as const,
  assignees: (projectId: string) =>
    ["projects", projectId, "assignees"] as const,
  runDashboard: (id: string) => ["runs", id, "dashboard"] as const,
  myWork: ["me", "work"] as const,
  onboarding: ["org", "onboarding"] as const,
  customFields: ["custom-fields"] as const,
  fieldSets: ["field-sets"] as const,
  adminCaseTypes: ["admin", "case-types"] as const,
  adminJobs: ["admin", "jobs"] as const,
  job: (id: string) => ["jobs", id] as const,
  importMappings: (projectId: string) =>
    ["projects", projectId, "import-mappings"] as const,
  plans: (projectId: string) => ["projects", projectId, "plans"] as const,
  plan: (id: string) => ["plans", id] as const,
  issues: (projectId: string) => ["projects", projectId, "issues"] as const,
  issueList: (projectId: string, params: Record<string, unknown>) =>
    ["projects", projectId, "issues", params] as const,
  issue: (id: string) => ["issues", id] as const,
  requirements: (projectId: string) =>
    ["projects", projectId, "requirements"] as const,
  requirementList: (projectId: string, params: Record<string, unknown>) =>
    ["projects", projectId, "requirements", params] as const,
  requirement: (id: string) => ["requirements", id] as const,
  comments: (ownerType: string, ownerId: string) =>
    ["comments", ownerType, ownerId] as const,
  notifications: ["me", "notifications"] as const,
  // Under `notifications`, so invalidating the list (e.g. after mark-read) refreshes it too.
  notificationSummary: ["me", "notifications", "summary"] as const,
  notificationPrefs: ["me", "notification-preferences"] as const,
  recycleBin: ["admin", "recycle-bin"] as const,
  tokens: ["me", "tokens"] as const,
  tokenPolicy: ["me", "tokens", "policy"] as const,
  adminTokens: ["admin", "tokens"] as const,
  connections: ["me", "connections"] as const,
  adminConnections: ["admin", "connections"] as const,
  projectDashboard: (id: string, days: number) =>
    ["projects", id, "dashboard", days] as const,
  matrix: (id: string, params: Record<string, unknown>) =>
    ["projects", id, "dashboard", "matrix", params] as const,
  overview: (days: number) => ["overview", days] as const,
};

export const useMe = () =>
  useQuery({
    queryKey: keys.me,
    queryFn: () => api<Me>("/me"),
    retry: false,
    staleTime: 30_000,
  });

export const useProjects = () =>
  useQuery({
    queryKey: keys.projects,
    queryFn: () => api<Project[]>("/projects"),
  });

export const useProject = (id: string) =>
  useQuery({
    queryKey: keys.project(id),
    queryFn: () => api<Project>(`/projects/${id}`),
  });

export const useMembers = (id: string) =>
  useQuery({
    queryKey: keys.members(id),
    queryFn: () => api<Member[]>(`/projects/${id}/members`),
  });

/** Members plus admins: for "person" filters and issue assignees (admins work in every project). */
export const useProjectPeople = (id: string) =>
  useQuery({
    queryKey: keys.people(id),
    queryFn: () => api<ProjectPerson[]>(`/projects/${id}/people`),
  });

export const useActivity = (id: string) =>
  useQuery({
    queryKey: keys.activity(id),
    queryFn: () => api<Activity[]>(`/projects/${id}/activity?limit=50`),
  });

export interface ActivityFilter {
  actor_id?: string;
  entity_type?: string[];
  since?: string;
  until?: string;
}

/** Project activity with filters, newest first, paged with "Load more". */
export function useActivityFeed(id: string, filter: ActivityFilter) {
  return useInfiniteQuery({
    queryKey: [...keys.activity(id), filter],
    initialPageParam: "",
    queryFn: ({ pageParam }) => {
      const s = new URLSearchParams({ limit: "30" });
      if (pageParam) s.set("before", pageParam);
      if (filter.actor_id) s.set("actor_id", filter.actor_id);
      for (const t of filter.entity_type ?? []) s.append("entity_type", t);
      if (filter.since) s.set("since", filter.since);
      if (filter.until) s.set("until", filter.until);
      return api<Activity[]>(`/projects/${id}/activity?${s}`);
    },
    getNextPageParam: (last) =>
      last.length === 30 ? last[last.length - 1].at : undefined,
  });
}

export const useRoles = () =>
  useQuery({ queryKey: keys.roles, queryFn: () => api<Role[]>("/roles") });

export const usePermissionCatalog = () =>
  useQuery({
    queryKey: keys.permissions,
    queryFn: () => api<PermissionCatalog>("/permissions"),
    staleTime: Infinity,
  });

export const useDirectory = () =>
  useQuery({
    queryKey: keys.directory,
    queryFn: () => api<DirectoryUser[]>("/users"),
  });

export const useAdminUsers = () =>
  useQuery({
    queryKey: keys.adminUsers,
    queryFn: () => api<AdminUser[]>("/admin/users"),
  });

export const useInvites = () =>
  useQuery({
    queryKey: keys.invites,
    queryFn: () => api<Invite[]>("/admin/invites"),
  });

export const useSuites = (projectId: string) =>
  useQuery({
    queryKey: keys.suites(projectId),
    queryFn: () => api<Suite[]>(`/projects/${projectId}/suites`),
  });

export interface CaseQuery {
  suite_id?: string;
  section_id?: string;
  q?: string;
  priority?: string[];
  type_id?: string[];
  cf?: string[]; // custom field filters: "<field id>:<value>"
  automated?: boolean;
  offset?: number;
}

export function caseQueryString(
  params: CaseQuery & { limit?: number },
): string {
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
    queryFn: () =>
      api<CasePage>(
        `/projects/${projectId}/cases${caseQueryString({ ...params, limit: 200 })}`,
      ),
    placeholderData: keepPreviousData,
  });

export const useCase = (id: string | null) =>
  useQuery({
    queryKey: keys.testCase(id ?? ""),
    queryFn: () => api<CaseDetail>(`/cases/${id}`),
    enabled: !!id,
  });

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
  useQuery({
    queryKey: keys.caseTypes,
    queryFn: () => api<CaseType[]>("/case-types"),
    staleTime: 5 * 60_000,
  });

export const useAttachments = (ownerType: string, ownerId: string | null) =>
  useQuery({
    queryKey: keys.attachments(ownerType, ownerId ?? ""),
    queryFn: () =>
      api<AttachmentInfo[]>(
        `/attachments?owner_type=${ownerType}&owner_id=${ownerId}`,
      ),
    enabled: !!ownerId,
  });

export const useStatuses = () =>
  useQuery({
    queryKey: keys.statuses,
    queryFn: () => api<ResultStatus[]>("/result-statuses?all=true"),
    staleTime: 60_000,
  });

/** Status lookup by id, plus the ordered list. */
/** `list`: statuses people can pick (active). `byId`: every status, so old results keep their name. */
export function useStatusMap() {
  const { data = [] } = useStatuses();
  return {
    list: data.filter((s) => s.is_active),
    byId: new Map(data.map((s) => [s.id, s])),
  };
}

export const useOrgSettings = () =>
  useQuery({
    queryKey: keys.orgSettings,
    queryFn: () => api<OrgSettings>("/admin/settings"),
  });

export const useRuns = (projectId: string) =>
  useQuery({
    queryKey: keys.runs(projectId),
    queryFn: () => api<Run[]>(`/projects/${projectId}/runs`),
  });

export const useRun = (id: string) =>
  useQuery({ queryKey: keys.run(id), queryFn: () => api<Run>(`/runs/${id}`) });

export interface RunCaseQuery {
  status_id?: string[];
  assignee_id?: string;
  section_id?: string[];
  mine?: boolean;
  q?: string;
  /** One page (4F): how many rows, and how many to skip. */
  limit?: number;
  offset?: number;
}

export function useRunCases(runId: string, params: RunCaseQuery) {
  const search = new URLSearchParams();
  for (const s of params.status_id ?? []) search.append("status_id", s);
  if (params.assignee_id) search.set("assignee_id", params.assignee_id);
  for (const s of params.section_id ?? []) search.append("section_id", s);
  if (params.mine) search.set("mine", "true");
  if (params.q) search.set("q", params.q);
  search.set("limit", String(params.limit ?? 1000));
  if (params.offset) search.set("offset", String(params.offset));
  return useQuery({
    queryKey: keys.runCaseList(runId, { ...params }),
    queryFn: () => api<RunCasePage>(`/runs/${runId}/cases?${search}`),
    placeholderData: keepPreviousData,
  });
}

export const useRunCase = (id: string | null) =>
  useQuery({
    queryKey: keys.runCase(id ?? ""),
    queryFn: () => api<RunCaseDetail>(`/run-cases/${id}`),
    enabled: !!id,
  });

export const useAssignees = (projectId: string) =>
  useQuery({
    queryKey: keys.assignees(projectId),
    queryFn: () => api<Assignee[]>(`/projects/${projectId}/assignees`),
  });

/** Every live case in a project (paged 500 at a time), for pickers such as a run's manual selection. */
export const useAllCases = (projectId: string, enabled = true) =>
  useQuery({
    queryKey: [...keys.cases(projectId), "all"],
    enabled,
    queryFn: async () => {
      const all: CasePage["items"] = [];
      for (let offset = 0; ; offset += 500) {
        const page = await api<CasePage>(
          `/projects/${projectId}/cases?limit=500&offset=${offset}`,
        );
        all.push(...page.items);
        if (all.length >= page.total || page.items.length === 0) return all;
      }
    },
  });

export const useRunDashboard = (id: string, enabled = true) =>
  useQuery({
    queryKey: keys.runDashboard(id),
    queryFn: () => api<RunDashboard>(`/runs/${id}/dashboard`),
    enabled,
  });

export const useMyWork = () =>
  useQuery({ queryKey: keys.myWork, queryFn: () => api<MyWork>("/me/work") });

export const useOnboarding = (enabled = true) =>
  useQuery({
    queryKey: keys.onboarding,
    queryFn: () => api<Onboarding>("/org/onboarding"),
    enabled,
  });

// ------------------------------------------------------------------ custom fields (Phase 2A)
/** Every live field (admins also get inactive ones). Filter per form with fieldsFor(). */
export const useCustomFields = (includeInactive = false) =>
  useQuery({
    queryKey: [...keys.customFields, { includeInactive }],
    queryFn: () =>
      api<CustomField[]>(
        `/custom-fields${includeInactive ? "?include_inactive=true" : ""}`,
      ),
    staleTime: 60_000,
  });

/** Fields that apply to a form: active, in scope for the project and (for cases) in no field
 * set or in the chosen one. Mirrors app/core/custom_fields.py:applicable_fields. */
export function fieldsFor(
  all: CustomField[],
  entity: FieldEntity,
  projectId: string,
  fieldSetId?: string | null,
): CustomField[] {
  return all
    .filter(
      (f) =>
        f.entity === entity &&
        f.is_active &&
        (f.project_ids === null || f.project_ids.includes(projectId)) &&
        (entity !== "case" ||
          f.field_set_ids.length === 0 ||
          (!!fieldSetId && f.field_set_ids.includes(fieldSetId))),
    )
    .sort((a, b) => a.position - b.position);
}

export function useApplicableFields(
  entity: FieldEntity,
  projectId: string,
  fieldSetId?: string | null,
) {
  const { data } = useCustomFields();
  return useMemo(
    () => fieldsFor(data ?? [], entity, projectId, fieldSetId),
    [data, entity, projectId, fieldSetId],
  );
}

export const useFieldSets = () =>
  useQuery({
    queryKey: keys.fieldSets,
    queryFn: () => api<FieldSet[]>("/field-sets"),
    staleTime: 60_000,
  });

export const useAdminCaseTypes = () =>
  useQuery({
    queryKey: keys.adminCaseTypes,
    queryFn: () => api<CaseTypeAdmin[]>("/admin/case-types"),
  });

export const useAdminJobs = () =>
  useQuery({
    queryKey: keys.adminJobs,
    queryFn: () => api<Job[]>("/admin/jobs"),
    refetchInterval: 5000,
  });

/** Polls a background job every second until it finishes. */
export const useJob = (id: string | null) =>
  useQuery({
    queryKey: keys.job(id ?? ""),
    queryFn: () => api<Job>(`/jobs/${id}`),
    enabled: !!id,
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return status === "done" || status === "failed" ? false : 1000;
    },
  });

export const useImportMappings = (projectId: string, enabled = true) =>
  useQuery({
    queryKey: keys.importMappings(projectId),
    queryFn: () =>
      api<ImportMapping[]>(`/projects/${projectId}/import-mappings`),
    enabled,
  });

// ------------------------------------------------------------------ Phase 2B
export const usePlans = (projectId: string) =>
  useQuery({
    queryKey: keys.plans(projectId),
    queryFn: () => api<Plan[]>(`/projects/${projectId}/plans`),
  });

export const usePlan = (id: string) =>
  useQuery({
    queryKey: keys.plan(id),
    queryFn: () => api<PlanDetail>(`/plans/${id}`),
  });

export interface IssueQuery {
  q?: string;
  status?: string[];
  priority?: string[];
  assignee_id?: string;
  reporter_id?: string;
  sort?: "key" | "title" | "priority" | "due_date";
  direction?: "asc" | "desc";
}

export function useIssues(
  projectId: string,
  params: IssueQuery,
  enabled = true,
) {
  const search = new URLSearchParams();
  for (const s of params.status ?? []) search.append("status", s);
  for (const p of params.priority ?? []) search.append("priority", p);
  if (params.q) search.set("q", params.q);
  if (params.assignee_id) search.set("assignee_id", params.assignee_id);
  if (params.reporter_id) search.set("reporter_id", params.reporter_id);
  if (params.sort) search.set("sort", params.sort);
  if (params.direction) search.set("direction", params.direction);
  search.set("limit", "500");
  return useQuery({
    queryKey: keys.issueList(projectId, { ...params }),
    queryFn: () => api<IssuePage>(`/projects/${projectId}/issues?${search}`),
    placeholderData: keepPreviousData,
    enabled,
  });
}

export const useIssue = (id: string | null) =>
  useQuery({
    queryKey: keys.issue(id ?? ""),
    queryFn: () => api<IssueDetail>(`/issues/${id}`),
    enabled: !!id,
  });

export function useRequirements(
  projectId: string,
  params: { q?: string; tags?: string[]; uncovered?: boolean } = {},
) {
  const search = new URLSearchParams();
  if (params.q) search.set("q", params.q);
  for (const t of params.tags ?? []) search.append("tag", t);
  if (params.uncovered) search.set("uncovered", "true");
  return useQuery({
    queryKey: keys.requirementList(projectId, { ...params }),
    queryFn: () =>
      api<Requirement[]>(`/projects/${projectId}/requirements?${search}`),
    placeholderData: keepPreviousData,
  });
}

export const useRequirement = (id: string | null) =>
  useQuery({
    queryKey: keys.requirement(id ?? ""),
    queryFn: () => api<RequirementDetail>(`/requirements/${id}`),
    enabled: !!id,
  });

export const useComments = (ownerType: CommentOwner, ownerId: string) =>
  useQuery({
    queryKey: keys.comments(ownerType, ownerId),
    queryFn: () =>
      api<Comment[]>(`/comments?owner_type=${ownerType}&owner_id=${ownerId}`),
    enabled: !!ownerId,
  });

/** Polled every 30 seconds (no websockets yet). */
/** Polled every 30 s while the tab is visible: just the unread count and the newest time. */
export const useNotificationSummary = () =>
  useQuery({
    queryKey: keys.notificationSummary,
    queryFn: () =>
      api<{ unread: number; latest_at: string | null }>(
        "/me/notifications/summary",
      ),
    refetchInterval: 30_000,
    refetchIntervalInBackground: false,
  });

/** The latest 30 notifications. Fetched again only when the summary shows something changed. */
export function useNotifications() {
  const queryClient = useQueryClient();
  const summaryQuery = useNotificationSummary();
  const summary = summaryQuery.data;
  const summaryAt = summaryQuery.dataUpdatedAt;
  const list = useQuery({
    queryKey: keys.notifications,
    queryFn: () => api<NotificationList>("/me/notifications?limit=30"),
    staleTime: Infinity,
    refetchOnWindowFocus: false,
  });
  const data = list.data;
  const listAt = list.dataUpdatedAt;
  useEffect(() => {
    // Only a summary fetched after the list can tell us the list is out of date (no refetch loops).
    if (!summary || !data || list.isFetching || summaryAt <= listAt) return;
    const newest = data.items[0]?.created_at ?? null;
    const sameTime =
      (newest === null && summary.latest_at === null) ||
      (newest !== null &&
        summary.latest_at !== null &&
        Date.parse(newest) === Date.parse(summary.latest_at));
    if (!sameTime || data.unread !== summary.unread)
      queryClient.invalidateQueries({
        queryKey: keys.notifications,
        exact: true,
      });
  }, [summary, data, list.isFetching, summaryAt, listAt, queryClient]);
  return list;
}

export const useNotificationPrefs = () =>
  useQuery({
    queryKey: keys.notificationPrefs,
    queryFn: () => api<EmailPreference[]>("/me/notification-preferences"),
  });

export const useRecycleBin = () =>
  useQuery({
    queryKey: keys.recycleBin,
    queryFn: () => api<BinItem[]>("/admin/recycle-bin"),
  });

export const useProjectDashboard = (id: string, days: number, enabled = true) =>
  useQuery({
    queryKey: keys.projectDashboard(id, days),
    queryFn: () =>
      api<ProjectDashboard>(`/projects/${id}/dashboard?days=${days}`),
    placeholderData: keepPreviousData,
    enabled,
  });

export function useExecutionMatrix(
  id: string,
  params: { suite_id?: string; failing_only?: boolean; flaky_only?: boolean },
  enabled = true,
) {
  const s = matrixParams(params);
  return useQuery({
    queryKey: keys.matrix(id, { ...params }),
    queryFn: () =>
      api<ExecutionMatrix>(`/projects/${id}/dashboard/matrix?${s}`),
    placeholderData: keepPreviousData,
    enabled,
  });
}

/** Query string shared by the matrix and its CSV download. */
function matrixParams(params: {
  suite_id?: string;
  failing_only?: boolean;
  flaky_only?: boolean;
}) {
  const s = new URLSearchParams({ runs: "10" });
  if (params.suite_id) s.set("suite_id", params.suite_id);
  if (params.failing_only) s.set("failing_only", "true");
  if (params.flaky_only) s.set("flaky_only", "true");
  return s;
}

export const useOverview = (days: number, enabled = true) =>
  useQuery({
    queryKey: keys.overview(days),
    queryFn: () => api<Overview>(`/overview?days=${days}`),
    placeholderData: keepPreviousData,
    enabled,
  });

export const useTokens = () =>
  useQuery({
    queryKey: keys.tokens,
    queryFn: () => api<ApiTokenInfo[]>("/me/tokens"),
  });

export const useTokenPolicy = () =>
  useQuery({
    queryKey: keys.tokenPolicy,
    queryFn: () => api<TokenPolicy>("/me/tokens/policy"),
  });

export const useAdminTokens = () =>
  useQuery({
    queryKey: keys.adminTokens,
    queryFn: () => api<AdminApiToken[]>("/admin/tokens"),
  });

export const useConnections = () =>
  useQuery({
    queryKey: keys.connections,
    queryFn: () => api<Connection[]>("/me/connections"),
  });

export const useAdminConnections = () =>
  useQuery({
    queryKey: keys.adminConnections,
    queryFn: () => api<AdminConnection[]>("/admin/connections"),
  });

export const useSearch = (q: string) =>
  useQuery({
    queryKey: ["search", q],
    queryFn: () =>
      api<SearchResult>(`/search?${new URLSearchParams({ q, limit: "5" })}`),
    enabled: q.trim().length >= 2,
    placeholderData: keepPreviousData,
    staleTime: 10_000,
  });
