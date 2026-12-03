import type {
  Automation,
  ChecklistItem,
  CurrentTool,
  Onboarding,
  Tracker,
} from "../../api/types";

export const TOOLS: { value: CurrentTool; label: string }[] = [
  { value: "spreadsheets", label: "Spreadsheets" },
  { value: "testrail", label: "TestRail" },
  { value: "tuskr", label: "Tuskr" },
  { value: "other", label: "Another tool" },
  { value: "none", label: "Nothing yet" },
];

export const AUTOMATION: { value: Automation; label: string }[] = [
  { value: "playwright", label: "Playwright" },
  { value: "cypress", label: "Cypress" },
  { value: "selenium", label: "Selenium" },
  { value: "other", label: "Another framework" },
  { value: "none", label: "No automation" },
];

export const TRACKERS: { value: Tracker; label: string }[] = [
  { value: "azure_devops", label: "Azure DevOps" },
  { value: "jira", label: "Jira" },
  { value: "github", label: "GitHub" },
  { value: "other", label: "Another tracker" },
  { value: "none", label: "None" },
];

const label = <T extends string>(
  list: { value: T; label: string }[],
  v: T | null,
) => list.find((o) => o.value === v)?.label;

/** Checklist wording follows the sign-up answers. */
export function checklistLabel(item: ChecklistItem, state: Onboarding): string {
  switch (item.key) {
    case "create_project":
      return "Create a project";
    case "invite_team":
      return "Invite your team";
    case "import_cases":
      return state.current_tool === "spreadsheets"
        ? "Import your spreadsheet of test cases"
        : `Import test cases${state.current_tool && state.current_tool !== "other" ? ` from ${label(TOOLS, state.current_tool)}` : ""} (CSV)`;
    case "first_run":
      return "Create your first test run";
    case "connect_automation":
      return state.automation === "other"
        ? "Connect your test automation"
        : `Connect ${label(AUTOMATION, state.automation)}`;
    case "connect_tracker":
      return state.tracker === "other"
        ? "Connect your issue tracker"
        : `Connect ${label(TRACKERS, state.tracker)}`;
  }
}
