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
  position: number;
  version_no: number;
  updated_at: string;
}

export interface CaseDetail extends CaseSummary {
  external_id: string | null;
  automation_id: string | null;
  preconditions: string;
  steps: Step[];
  created_at: string;
  created_by_name: string | null;
  updated_by_name: string | null;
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
  | "estimate";

export interface ImportPreview {
  headers: string[];
  rows: string[][];
  row_count: number;
  delimiter: string;
  mapping: Partial<Record<ImportField, number>>;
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
