// The parts of TestHub's API the extension uses (mirrors web/src/api/types.ts).

export interface Me {
  user: { id: string; name: string; email: string };
  org: { id: string; name: string };
}

export interface Project {
  id: string;
  key: string;
  name: string;
  my_permissions: string[];
}

export interface Run {
  id: string;
  key: string;
  project_id: string;
  name: string;
  is_locked: boolean;
  created_at: string;
  total: number;
  completed: number;
  percent_complete: number;
  counts: { status_id: string; count: number }[];
}

export interface RunCase {
  id: string;
  case_id: string;
  key: string;
  title: string;
  suite_id: string;
  section_id: string;
  suite_name: string;
  section_name: string;
  priority: string;
  assignee_id: string | null;
  assignee_name: string | null;
  status_id: string;
}

export interface Step {
  instruction: string;
  expected: string;
}

export interface RunResult {
  id: string;
  status_id: string;
  comment: string;
  created_by_name: string | null;
  created_at: string;
  files: { id: string; filename: string }[];
}

export interface RunCaseDetail extends RunCase {
  run_locked: boolean;
  preconditions: string;
  steps: Step[];
  results: RunResult[];
}

export interface ResultStatus {
  id: string;
  system_key: string;
  name: string;
  color: string;
  is_active: boolean;
  position: number;
}

export interface Section {
  id: string;
  suite_id: string;
  name: string;
  case_count: number;
}

export interface Suite {
  id: string;
  name: string;
  case_count: number;
  sections: Section[];
}

export interface CaseSummary {
  id: string;
  key: string;
  title: string;
  section_id: string;
}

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

export interface CustomField {
  id: string;
  entity: "case" | "result";
  type: FieldType;
  name: string;
  options: { choices?: { id: string; label: string }[] };
  required: boolean;
  position: number;
  project_ids: string[] | null;
  is_active: boolean;
}
