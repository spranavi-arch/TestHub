import type { Activity } from "../../api/types";

const FIELD_LABELS: Record<string, string> = {
  name: "name",
  key: "key",
  description: "description",
};

const count = (n: unknown, noun: string) =>
  typeof n === "number" && n > 0
    ? ` and ${n} ${noun}${n === 1 ? "" : "s"}`
    : "";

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
    case "invite.updated":
      return `changed the invitation for ${str(d.email)}`;
    case "token.created":
      return `created ${d.scope === "write" ? "a read-and-write" : "a read-only"} API token "${str(d.name)}"`;
    case "token.revoked":
      return `revoked API token "${str(d.name)}"`;
    case "suite.created":
      return `created suite ${str(d.name)}`;
    case "suite.updated":
      return d.name
        ? `renamed a suite to ${str((d.name as { to?: string }).to)}`
        : "updated a suite";
    case "suite.deleted":
      return `deleted suite ${str(d.name)}${count(d.cases, "test case")}`;
    case "section.created":
      return `added section ${str(d.name)} to ${str(d.suite)}`;
    case "section.updated":
      return d.name
        ? `renamed a section to ${str((d.name as { to?: string }).to)}`
        : "updated a section";
    case "section.deleted":
      return `deleted section ${str(d.name)}${count(d.cases, "test case")}`;
    case "case.created":
      return `created test case ${str(d.title)}`;
    case "case.updated":
      return `edited test case ${str(d.title)} (version ${d.version})`;
    case "case.moved":
      return `moved test case ${str(d.title)} to ${str(d.section)}`;
    case "case.deleted":
      return `deleted test case ${str(d.title)}`;
    case "cases.imported":
      return `imported ${d.count} test cases${d.file ? ` from ${str(d.file)}` : ""}`;
    case "cases.moved":
      return `moved ${d.count} test cases to ${str(d.section)}`;
    case "cases.updated":
      return `updated ${d.count} test cases`;
    case "cases.deleted":
      return `deleted ${d.count} test cases`;
    case "run.created":
      return `created test run ${str(d.name)} with ${d.cases} test cases`;
    case "run.updated":
      return `edited test run ${str(d.name)}`;
    case "run.deleted":
      return `deleted test run ${str(d.name)}`;
    case "plan.created":
      return `created test plan ${str(d.name)}`;
    case "plan.updated":
      return `edited test plan ${str(d.name)}`;
    case "plan.deleted":
      return `deleted test plan ${str(d.name)} (its runs were kept)`;
    case "plan.runs_changed":
      return `changed the runs in test plan ${str(d.name)}`;
    case "plan.duplicated":
      return `created test plan ${str(d.name)} as a copy of ${str(d.from)}`;
    case "issue.created":
      return d.automatic
        ? `created issue ${str(d.title)} from a failed result`
        : `reported issue ${str(d.title)}`;
    case "issue.updated":
      return `edited issue ${str(d.title)}`;
    case "issue.status_changed":
      return `moved issue ${str(d.title)} to ${str(d.to).replace("_", " ")}`;
    case "issue.deleted":
      return `deleted issue ${str(d.title)}`;
    case "requirement.created":
      return `added requirement ${str(d.name)}`;
    case "requirement.updated":
      return `edited requirement ${str(d.name)}`;
    case "requirement.deleted":
      return `deleted requirement ${str(d.name)}`;
    case "requirement.cases_changed":
      return `changed the test cases linked to requirement ${str(d.name)}`;
    case "run.locked":
      return `locked test run ${str(d.name)}`;
    case "run.unlocked":
      return `unlocked test run ${str(d.name)}`;
    case "run.selection_changed": {
      const parts = [
        d.added ? `added ${d.added}` : "",
        d.removed ? `removed ${d.removed}` : "",
        d.updated ? `updated ${d.updated} to the latest version` : "",
      ].filter(Boolean);
      return `changed the selection of ${str(d.name)}${parts.length ? ` (${parts.join(", ")})` : ""}`;
    }
    case "run.assigned":
      return d.assignee
        ? `assigned ${d.count} test case${d.count === 1 ? "" : "s"} in ${str(d.name)} to ${str(d.assignee)}`
        : `unassigned ${d.count} test case${d.count === 1 ? "" : "s"} in ${str(d.name)}`;
    case "comment.created":
      return `commented on ${str(d.on)}`;
    case "comment.deleted":
      return `deleted a comment on ${str(d.on)}`;
    default: {
      const [kind, verb] = a.action.split(".");
      const noun = NOUNS[kind];
      if (noun && verb === "restored")
        return `restored ${noun} ${str(d.name)} from the recycle bin`;
      if (noun && verb === "purged")
        return `deleted ${noun} ${str(d.name)} for good`;
      return a.action;
    }
  }
}

const NOUNS: Record<string, string> = {
  suite: "suite",
  section: "section",
  case: "test case",
  run: "test run",
  plan: "test plan",
  issue: "issue",
  requirement: "requirement",
};
