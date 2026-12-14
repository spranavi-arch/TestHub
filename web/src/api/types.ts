export type Theme = "system" | "light" | "dark";

export interface User {
  id: string;
  email: string;
  name: string;
  initials: string;
  is_admin: boolean;
  is_active: boolean;
  locale: string;
  timezone: string;
  theme: Theme;
  /** A fixed organisation's shared admin login (no mailbox), protected from other admins. */
  is_builtin: boolean;
  /** Set for a built-in admin's first sign-in or after a server reset. */
  must_change_password: boolean;
}

export interface Org {
  id: string;
  name: string;
  slug: string;
  plan: string;
}

export interface MyProject {
  id: string;
  number: number;
  key: string;
  name: string;
  permissions: string[];
}

export interface Me {
  app_name: string;
  user: User;
  org: Org;
  projects: MyProject[];
}

export interface Project {
  id: string;
  number: number;
  key: string;
  name: string;
  description: string;
  created_at: string;
  member_count: number;
  my_permissions: string[];
}

export interface Member {
  user_id: string;
  name: string;
  email: string;
  initials: string;
  is_active: boolean;
  role_id: string;
  role_name: string;
}

export interface Activity {
  id: string;
  at: string;
  action: string;
  entity_type: string;
  entity_id: string | null;
  actor_id: string | null;
  actor_name: string | null;
  diff: Record<string, unknown>;
}

export interface Role {
  id: string;
  name: string;
  permissions: string[];
  is_system: boolean;
  member_count: number;
}

export interface PermissionCatalog {
  areas: string[];
  actions: string[];
  permissions: string[];
  /** Ticking the key also gives the value (Reports › View gives Dashboard › View). */
  implies?: Record<string, string>;
}

export interface DirectoryUser {
  id: string;
  name: string;
  email: string;
  initials: string;
  is_active: boolean;
}

export interface AdminUser extends DirectoryUser {
  is_admin: boolean;
  is_builtin: boolean;
  must_change_password: boolean;
  locked_until: string | null;
  created_at: string;
}

export interface Invite {
  id: string;
  email: string;
  is_admin: boolean;
  project_roles: { project_id: string; role_id: string }[];
  created_at: string;
  expires_at: string;
  email_sent: boolean;
  invite_url: string | null;
}

export interface InvitePublic {
  email: string;
  org_name: string;
  invited_by: string | null;
  status: "pending" | "accepted" | "expired";
}

// ------------------------------------------------------------------ repository
export type Priority = "critical" | "high" | "medium" | "low";

export interface Section {
  id: string;
  suite_id: string;
  name: string;
  description: string;
  position: number;
  case_count: number;
}

export interface Suite {
  id: string;
  name: string;
  description: string;
  position: number;
  case_count: number;
  sections: Section[];
}

export interface CaseType {
  id: string;
  name: string;
  position: number;
}

export interface Step {
  instruction: string;
  expected: string;
}

export interface CaseSummary {
  id: string;
  key: string;
  number: number;
  title: string;
  suite_id: string;
  section_id: string;
  type_id: string | null;
  type_name: string | null;
  priority: Priority;
  estimate_minutes: number | null;
  is_automated: boolean;
  /** A ticket id (JIRA-123) or a link. */
  user_story: string | null;
  position: number;
  version_no: number;
  updated_at: string;
  /** Status ids of the latest results across runs, oldest first (up to 5). */
  trend: string[];
}

export interface CaseDetail extends CaseSummary {
  external_id: string | null;
  automation_id: string | null;
  preconditions: string;
  steps: Step[];
  created_at: string;
  created_by_name: string | null;
  updated_by_name: string | null;
  field_set_id: string | null;
  custom_values: CustomValues;
  /** Requirement keys, requirement External IDs or ticket ids. */
  references: string[];
  /** Linked requirements (empty without Requirements › View). */
  requirements: { id: string; key: string; name: string }[];
}

export interface CasePage {
  items: CaseSummary[];
  total: number;
}

export interface VersionSummary {
  version_no: number;
  title: string;
  created_at: string;
  created_by_name: string | null;
}

export interface VersionDetail extends VersionSummary {
  id: string;
  preconditions: string;
  steps: Step[];
  type_id: string | null;
  type_name: string | null;
  priority: Priority;
  estimate_minutes: number | null;
  custom_values: CustomValues;
}

export type ImportField =
  | "suite"
  | "section"
  | "title"
  | "preconditions"
  | "steps"
  | "expected"
  | "priority"
  | "type"
  | "estimate"
  | "external_id"
  | "automation_id"
  | "references"
  | "automated"
  | "user_story";

export interface ImportPreview {
  headers: string[];
  rows: string[][];
  row_count: number;
  delimiter: string;
  mapping: Record<string, number>; // ImportField or "cf:<field id>"
  custom_fields: ImportCustomField[];
  background: boolean;
}

export interface ImportCustomField {
  key: string;
  name: string;
  type: FieldType;
  required: boolean;
}

export interface ImportMapping {
  id: string;
  name: string;
  mapping: Record<string, string>; // field -> column header
  created_at: string;
}

export interface ImportResult {
  cases: number;
  suites: number;
  sections: number;
}

export interface AttachmentInfo {
  id: string;
  owner_type: string;
  owner_id: string;
  filename: string;
  size: number;
  mime: string;
  created_at: string;
}

export interface ResultStatus {
  id: string;
  slot: number;
  system_key: string;
  name: string;
  color: string;
  is_final: boolean;
  position: number;
  is_active: boolean;
}

export type TokenDays = 30 | 90 | 365;

/** The organisation's rules for API tokens and Claude (Admin › Settings). */
export interface TokenPolicy {
  api_tokens_enabled: boolean;
  mcp_enabled: boolean;
  tokens_read_only: boolean;
  max_token_days: TokenDays;
  /** The TestHub browser extension (5C); not affected by the token or Claude switches. */
  extension_enabled: boolean;
}

export interface OrgSettings extends TokenPolicy {
  default_estimate_minutes: number | null;
  auto_issue_on_failed: boolean;
}

export interface SelectionFilter {
  suite_ids: string[];
  section_ids: string[];
  type_ids: string[];
  priorities: Priority[];
}

export interface Selection {
  mode: "all" | "filter" | "manual";
  filter: SelectionFilter;
  case_ids: string[];
}

export interface Run {
  id: string;
  key: string;
  number: number;
  project_id: string;
  name: string;
  description: string;
  deadline: string | null;
  selection_mode: Selection["mode"];
  selection_filter: Partial<SelectionFilter>;
  is_locked: boolean;
  locked_by_name: string | null;
  locked_at: string | null;
  created_by_name: string | null;
  created_at: string;
  total: number;
  completed: number;
  percent_complete: number;
  counts: { status_id: string; count: number }[];
  assignee_count: number;
  plan_id: string | null;
  plan_key: string | null;
  plan_name: string | null;
}

export interface RunCase {
  id: string;
  case_id: string;
  key: string;
  title: string;
  suite_name: string;
  section_name: string;
  priority: Priority;
  type_name: string | null;
  estimate_minutes: number | null;
  assignee_id: string | null;
  assignee_name: string | null;
  status_id: string;
  last_result_at: string | null;
  version_no: number;
  latest_version_no: number;
  case_deleted: boolean;
}

export interface RunCasePage {
  items: RunCase[];
  total: number;
}

export interface RunResult {
  id: string;
  run_case_id: string;
  status_id: string;
  comment: string;
  time_spent_min: number | null;
  created_by: string | null;
  created_by_name: string | null;
  created_at: string;
  updated_at: string;
  can_edit: boolean;
  custom_values: CustomValues;
  files: AttachmentInfo[];
  issues: IssueRef[];
}

export interface RunCaseDetail extends RunCase {
  run_id: string;
  run_key: string;
  run_name: string;
  run_locked: boolean;
  preconditions: string;
  steps: Step[];
  case_custom_values: CustomValues;
  results: RunResult[];
}

export interface ProjectPerson {
  user_id: string;
  name: string;
  initials: string;
  is_active: boolean;
}

export interface Assignee {
  user_id: string;
  name: string;
  initials: string;
}

export interface BurndownPoint {
  date: string;
  remaining: number | null;
  ideal: number | null;
}

export interface WorkloadRow {
  user_id: string | null;
  name: string;
  cases: number;
  completed: number;
  estimate_minutes: number;
  time_spent_minutes: number | null;
}

export interface RunDashboard {
  run: Run;
  burndown: BurndownPoint[];
  workload: WorkloadRow[];
  total_estimate_minutes: number;
  total_time_spent_minutes: number | null;
  can_see_everyones_time: boolean;
  status_counts: StatusCount[];
  breakdown_by_section: SectionBreakdown[];
  failure_by_suite: SuiteFailure[];
  recent_results: RecentResult[];
  details: RunDetails | null;
}

export interface StatusCount {
  status_id: string;
  count: number;
}

export interface SectionBreakdown {
  section_id: string;
  suite_name: string;
  section_name: string;
  total: number;
  counts: StatusCount[];
}

export interface SuiteFailure {
  suite_id: string;
  suite_name: string;
  failed: number;
  total: number;
  rate: number;
}

export interface RecentResult {
  id: string;
  run_case_id: string;
  case_key: string;
  title: string;
  status_id: string;
  by_name: string | null;
  at: string;
}

export interface RunDetails {
  description: string;
  created_by_name: string | null;
  created_at: string;
  plan_id: string | null;
  plan_name: string | null;
  plan_key: string | null;
  selection_mode: "all" | "filter" | "manual";
  selection_summary: string;
  is_locked: boolean;
  locked_by_name: string | null;
  locked_at: string | null;
}

export interface ProjectDashboard {
  days: number;
  since: string;
  tiles: {
    cases: number;
    active_runs: number;
    active_total: number;
    active_completed: number;
    percent_complete: number;
    results: number;
    passed: number;
    percent_passed: number | null;
    open_issues: number;
    overdue_runs: number;
  };
  daily: { date: string; counts: StatusCount[] }[];
  status_breakdown: StatusCount[];
  workload: {
    user_id: string | null;
    name: string;
    assigned: number;
    completed: number;
    results: number;
    estimate_minutes: number;
    time_spent_minutes: number;
  }[];
  failure_by_suite: SuiteFailure[];
  repository: RepositoryStats | null;
}

export interface RepositoryStats {
  cases: number;
  automated: number;
  percent_automated: number;
  by_priority: { label: string; count: number }[];
  by_type: { label: string; count: number }[];
  by_suite: {
    suite_id: string;
    suite_name: string;
    cases: number;
    automated: number;
  }[];
  /** null when you can't see requirements */
  requirements: number | null;
  uncovered_requirements: number | null;
}

export interface ExecutionMatrix {
  runs: { id: string; key: string; name: string; created_at: string }[];
  rows: {
    case_id: string;
    key: string;
    title: string;
    suite_name: string;
    cells: (string | null)[];
    failures: number;
    flaky: boolean;
  }[];
  total_cases: number;
  limited: boolean;
  flaky_cases: number;
}

export interface Overview {
  days: number;
  since: string;
  projects: {
    project_id: string;
    key: string;
    name: string;
    cases: number;
    automated: number;
    percent_automated: number;
    active_runs: number;
    overdue_runs: number;
    results: number;
    passed: number;
    failed: number;
    percent_passed: number | null;
    open_issues: number;
  }[];
  people: {
    user_id: string;
    name: string;
    results: number;
    remaining: number;
    remaining_estimate_minutes: number;
    projects: number;
  }[];
}

export interface MyRun {
  id: string;
  key: string;
  name: string;
  project_id: string;
  project_name: string;
  deadline: string | null;
  my_total: number;
  my_completed: number;
}

export interface MyQueueItem {
  run_case_id: string;
  run_id: string;
  run_key: string;
  run_name: string;
  project_id: string;
  key: string;
  title: string;
  priority: Priority;
  status_id: string;
  deadline: string | null;
}

export interface MyWork {
  runs: MyRun[];
  queue: MyQueueItem[];
}

export type CurrentTool =
  "spreadsheets" | "testrail" | "tuskr" | "other" | "none";
export type Automation =
  "playwright" | "cypress" | "selenium" | "other" | "none";
export type Tracker = "azure_devops" | "jira" | "github" | "other" | "none";

export interface ChecklistItem {
  key:
    | "create_project"
    | "invite_team"
    | "import_cases"
    | "first_run"
    | "connect_automation"
    | "connect_tracker";
  done: boolean;
  coming_soon: boolean;
}

export interface Onboarding {
  current_tool: CurrentTool | null;
  automation: Automation | null;
  tracker: Tracker | null;
  answered: boolean;
  dismissed: boolean;
  checklist: ChecklistItem[];
}

export type OnboardingAnswers = Pick<
  Onboarding,
  "current_tool" | "automation" | "tracker"
>;

// ------------------------------------------------------------------ custom fields (Phase 2A)
export type FieldType =
  | "checkbox"
  | "date"
  | "dropdown"
  | "integer"
  | "multiselect"
  | "steps"
  | "text"
  | "textarea"
  | "url"
  | "user";

export type FieldEntity = "case" | "result";

export interface Choice {
  id: string;
  label: string;
}

export interface FieldOptions {
  choices?: Choice[];
  expected?: boolean; // steps: has an Expected column
  rich?: boolean; // textarea: rich text
}

export interface CustomField {
  id: string;
  entity: FieldEntity;
  type: FieldType;
  name: string;
  description: string;
  options: FieldOptions;
  required: boolean;
  position: number;
  project_ids: string[] | null;
  is_active: boolean;
  field_set_ids: string[];
}

/** Stored values, keyed by field id. */
export type CustomValues = Record<string, unknown>;

export interface FieldSet {
  id: string;
  name: string;
  field_ids: string[];
  case_count: number;
}

export interface CaseTypeAdmin {
  id: string;
  name: string;
  position: number;
  case_count: number;
}

export type JobStatus = "queued" | "running" | "done" | "failed";

export interface Job {
  id: string;
  kind: string;
  status: JobStatus;
  progress: number;
  result: Record<string, unknown> | null;
  error: string | null;
  project_id: string | null;
  created_by_name: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

// ------------------------------------------------------------------ Phase 2B
export interface Plan {
  id: string;
  key: string;
  number: number;
  project_id: string;
  name: string;
  description: string;
  created_by_name: string | null;
  created_at: string;
  run_count: number;
  total: number;
  completed: number;
  percent_complete: number;
  passed: number;
  percent_passed: number;
  overdue_runs: number;
  counts: { status_id: string; count: number }[];
}

export interface PlanDetail extends Plan {
  runs: Run[];
  skipped_runs?: string[];
}

export type IssueStatus =
  "new" | "in_progress" | "resolved" | "blocked" | "closed";

export interface IssueRef {
  id: string;
  key: string;
  title: string;
  status: IssueStatus;
}

export interface Issue {
  id: string;
  key: string;
  number: number;
  project_id: string;
  title: string;
  status: IssueStatus;
  priority: Priority;
  assignee_id: string | null;
  assignee_name: string | null;
  reporter_id: string | null;
  reporter_name: string | null;
  due_date: string | null;
  estimate_minutes: number | null;
  time_spent_minutes: number | null;
  created_at: string;
  updated_at: string;
  result_count: number;
}

export interface LinkedResult {
  result_id: string;
  run_id: string;
  run_key: string;
  run_name: string;
  run_case_id: string;
  case_key: string;
  case_title: string;
  status_id: string;
  created_by_name: string | null;
  created_at: string;
}

export interface IssueEvent {
  id: string;
  kind: "created" | "updated" | "status" | "linked" | "unlinked";
  data: Record<string, unknown>;
  actor_name: string | null;
  created_at: string;
}

export interface IssueDetail extends Issue {
  description: string;
  results: LinkedResult[];
  events: IssueEvent[];
}

export interface IssuePage {
  items: Issue[];
  total: number;
}

export type RequirementStatus =
  "not_tested" | "in_progress" | "passed" | "failed" | "blocked";

export interface Requirement {
  id: string;
  key: string;
  number: number;
  project_id: string;
  name: string;
  external_id: string | null;
  tags: string[];
  status: RequirementStatus;
  case_count: number;
  created_at: string;
  updated_at: string;
}

export interface RequirementCase {
  id: string;
  key: string;
  title: string;
  priority: Priority;
  via: "link" | "reference";
  status_id: string | null;
  trend: string[];
}

export interface RequirementDetail extends Requirement {
  description: string;
  created_by_name: string | null;
  cases: RequirementCase[];
}

// ------------------------------------------------------------------ 2C collaboration
export type CommentOwner = "case" | "run" | "issue" | "requirement";

export interface Comment {
  id: string;
  owner_type: CommentOwner;
  owner_id: string;
  parent_id: string | null;
  body: string;
  author_id: string | null;
  author_name: string | null;
  created_at: string;
  edited_at: string | null;
  deleted: boolean;
  can_edit: boolean;
  can_delete: boolean;
}

export type NotificationKind = "mention" | "run_assigned" | "issue_assigned";

export interface AppNotification {
  id: string;
  kind: NotificationKind;
  project_id: string | null;
  actor_name: string | null;
  title: string;
  text: string;
  path: string;
  created_at: string;
  read: boolean;
}

export interface NotificationList {
  items: AppNotification[];
  unread: number;
}

export interface EmailPreference {
  kind: NotificationKind;
  label: string;
  email: boolean;
}

export type BinKind =
  "suite" | "section" | "case" | "run" | "plan" | "issue" | "requirement";

export interface BinItem {
  kind: BinKind;
  id: string;
  project_id: string;
  project_name: string;
  name: string;
  detail: string;
  deleted_at: string;
  deleted_by_name: string | null;
}

export interface AuditEntry extends Activity {
  project_id: string | null;
  project_name: string | null;
}

export interface AuditPage {
  items: AuditEntry[];
  next_before: string | null;
}

export type TokenScope = "read" | "write";

export interface ApiTokenInfo {
  id: string;
  name: string;
  prefix: string;
  scope: TokenScope;
  created_at: string;
  expires_at: string;
  last_used_at: string | null;
  revoked_at: string | null;
  status: "active" | "expired" | "revoked";
}

export interface ApiTokenCreated extends ApiTokenInfo {
  token: string;
}

export interface AdminApiToken extends ApiTokenInfo {
  user_id: string;
  user_name: string;
  user_email: string;
}

// ------------------------------------------------------------------ connected apps (OAuth)
export interface ConsentRequest {
  status: "valid" | "expired" | "used" | "invalid";
  /** "extension": TestHub's own browser extension, which always records results. */
  kind: "mcp" | "extension";
  app_name: string | null;
  app_host: string | null;
  user_name: string | null;
  user_email: string | null;
  org_name: string | null;
  write_allowed: boolean;
  /** Why the organisation doesn't allow connecting apps right now, if it doesn't. */
  refused: string | null;
}

export interface Connection {
  id: string;
  app_name: string;
  app_host: string;
  scope: TokenScope;
  created_at: string;
  last_used_at: string | null;
}

export interface AdminConnection extends Connection {
  user_id: string;
  user_name: string;
  user_email: string;
}

export interface ResetLink {
  status: "valid" | "used" | "expired" | "invalid";
  email: string | null;
}

// ------------------------------------------------------------------ search (Ctrl K)
export type SearchKind =
  "case" | "run" | "plan" | "issue" | "requirement" | "project";

export interface SearchItem {
  kind: SearchKind;
  id: string;
  key: string;
  title: string;
  project_id: string;
  project_key: string;
  /** Where the web app opens it. */
  path: string;
}

export interface SearchResult {
  query: string;
  groups: { kind: SearchKind; items: SearchItem[] }[];
}
