# TestHub database

This file explains every table and every column in TestHub's Postgres database, and where each one is used in the app.

- **Table definitions:** `api/app/models/`
- **Migrations that create and change them:** `api/alembic/versions/` (0001 to 0010)
- **Current as of:** 2026-12-07, after moving sessions from Redis to Postgres (migration 0010)

There are 34 tables, in seven groups:

1. [Organisation, people and access](#1-organisation-people-and-access)
2. [Test case repository](#2-test-case-repository)
3. [Test runs and results](#3-test-runs-and-results)
4. [Test plans, issues and requirements](#4-test-plans-issues-and-requirements)
5. [Custom fields and CSV import](#5-custom-fields-and-csv-import)
6. [Comments and notifications](#6-comments-and-notifications)
7. [Audit, files, background jobs and keys](#7-audit-files-background-jobs-and-keys)

## How the tables fit together

```
organizations
 ├── users ──┬── project_members ── roles
 │           └── api_tokens
 ├── invitations
 ├── projects
 │    ├── test_suites → sections → test_cases → test_case_versions
 │    │                                 └── requirement_cases ── requirements
 │    ├── test_plans ← test_runs → run_cases → results ── result_issues ── issues → issue_events
 │    ├── comments → comment_mentions
 │    └── import_mappings
 ├── org-wide settings: result_statuses, test_case_types, custom_fields, field_sets → field_set_fields
 └── platform: activity_log, attachments, jobs, notifications, key_counters
```

## Rules that apply to every table

| Rule | What it means |
|---|---|
| **`id`** | Each row has a random UUID as its primary key. It is used in API URLs (`/api/v1/issues/{id}`) and is never shown to people. The link tables (`project_members`, `field_set_fields`, `result_issues`, `requirement_cases`, `comment_mentions`) and `key_counters` have no `id`; their primary key is the pair of linked ids. |
| **`org_id`** | Every table has one. Postgres row-level security reads it, so one organisation can never see another's rows, even if the API code has a bug. The API sets the current organisation at the start of each request. |
| **`created_at` / `updated_at`** | Set by the database. `created_at` drives "newest first" sorting and the dates on screen; `updated_at` changes on every save. |
| **`created_by`** | The user who created the row. Shown as "Created by" in detail panes. It is empty if that user was removed. |
| **`deleted_at`** | Soft delete. "Delete" in the app only sets this, and the item appears in **Admin › Recycle bin**. "Restore" clears it again; "Delete for good" removes the row. Lists, search, dashboards and Claude all skip rows that have `deleted_at` set. |
| **`number`** | A per-project counter behind human keys: test case MM-12, run MM-R3, plan MM-P2, issue MM-I4, requirement MM-Q1. Only the number is stored; the key is built from the project key plus a letter (`api/app/core/keys.py`). Numbers come from `key_counters` and are never reused. |
| **`position`** | Display order for things you can reorder (suites, sections, cases, statuses, fields). A smaller number is shown higher. |
| **`owner_type` + `owner_id`** | Lets one table attach to several kinds of item. `comments` and `attachments` use it; for example `owner_type = "issue"` with the issue's id. |
| **JSON columns** (`settings`, `custom_values`, `payload`, `diff` and so on) | Flexible data that doesn't need its own columns. The shape of each is described below. |

## 1. Organisation, people and access

### `organizations`

One company. Everything else belongs to exactly one organisation.

| Column | Meaning | Where it is used |
|---|---|---|
| `id` | Organisation id | Sign-up creates it; every other table points to it through `org_id`. |
| `name` | Company name | Entered at sign-up; shown in the top-left of the sidebar and on the PDF run report. |
| `slug` | URL-safe form of the name, unique | Made from the name at sign-up. Not shown anywhere yet; kept for future per-org URLs. |
| `plan` | Pricing plan, always `"free"` | Not used yet; kept for billing. |
| `settings` | JSON of org-wide settings | **Admin › Settings:** `default_estimate_minutes` (pre-fills the estimate on new cases) and `auto_issue_on_failed` (create an issue for every Failed result). Also stores `onboarding`, the three sign-up answers that drive the getting-started checklist. |
| `created_at` | When the organisation signed up | Not shown. |

### `users`

One person. A user belongs to one organisation; their email is unique across the whole system.

| Column | Meaning | Where it is used |
|---|---|---|
| `org_id` | Their organisation | Row-level security; sign-in loads the organisation from here. |
| `email` | Sign-in email, unique | Sign-in form, **Admin › Users**, invites, notification emails, and as a name Claude can use ("assign to tess@…"). |
| `name` | Full name | Shown everywhere a person appears: assignee, reporter, comment author, activity feed, @mention picker. |
| `initials` | Two letters made from the name | The avatar circles in lists, the top bar and comments. |
| `password_hash` | Argon2 hash of the password; the password itself is never stored | Checked at sign-in; replaced on password change. |
| `is_admin` | Organisation admin | Admins can see every project and the **Admin** menu. Set when inviting or in **Admin › Users**. |
| `is_active` | `false` = deactivated | **Admin › Users › Deactivate** signs them out everywhere and blocks sign-in. Inactive people are hidden from assignee pickers. |
| `locale` | Language code, default `en` | Stored and returned by `/me`; the app is English-only for now. |
| `timezone` | Their time zone, for example `Europe/London` | **Profile.** Used for dates on dashboards (results per day, burndown), the PDF report and emails. |
| `theme` | `light`, `dark` or `system` | **Profile** and the theme switch in the top bar. |
| `preferences` | JSON: `{"email": {"mention": false, …}}` | **Profile › Email notifications.** The kinds of notification email the person turned off (all are on by default). |
| `created_at`, `updated_at` | Standard | **Admin › Users** shows when someone joined. |

### `roles`

A named set of permissions. A person's role is chosen per project, so they can be a Lead in one project and a Tester in another.

| Column | Meaning | Where it is used |
|---|---|---|
| `name` | Role name, for example Tester, Lead or Contractor | **Admin › Roles**, and the role picker in project members and invites. |
| `permissions` | List of permission strings, for example `test_case.view`, `test_run.create`, `issue.delete`, `dashboard.view` | The permission grid in **Admin › Roles**. Every API route checks these (`api/app/core/permissions.py`); the web app hides buttons you can't use. |
| `is_system` | One of the seeded roles | Built-in roles can be edited but not deleted. |
| `created_at` | Standard | Not shown. |

### `projects`

One project, for example "Matter Manager" with key MM.

| Column | Meaning | Where it is used |
|---|---|---|
| `number` | Order the projects were created in | Sorts the project switcher and the Projects page. |
| `key` | Short prefix, for example `MM` | Starts every key in the project (MM-12, MM-R3). Set in **Project settings**; Claude and search accept it in place of the name. |
| `name` | Project name | Project switcher, page titles, Overview, Claude ("Matter Manager"). |
| `description` | Free text | **Project settings** and the Projects page. |
| `external_id`, `automation_id` | Unused columns | Created early for project-level IDs but never used. Test cases have their own columns with these names. |
| `created_by`, `created_at`, `updated_at` | Standard | Projects page. |
| `deleted_at` | Soft delete | Deleting a project moves it to the recycle bin. |

### `project_members`

Says "this person has this role in this project". The primary key is `project_id` + `user_id`.

| Column | Meaning | Where it is used |
|---|---|---|
| `project_id`, `user_id` | Who and where | **Project settings › Members**, and the people lists in filters and pickers (`GET /projects/{id}/people` adds the org admins). |
| `role_id` | Their role in this project | Decides what they can do there. People with no row see nothing in that project, unless they are admins. |
| `created_at` | When they were added | Not shown. |

### `invitations`

A pending invitation by email. Sign-up always creates a new organisation; joining an existing one needs an invite.

| Column | Meaning | Where it is used |
|---|---|---|
| `email` | Who is invited | **Admin › Users › Pending invites.** |
| `token_hash` | Hash of the secret in the invite link | Checked when the person opens the link and sets their password. |
| `is_admin` | Invite as an organisation admin | Copied to `users.is_admin` on acceptance. |
| `project_roles` | JSON list `[{"project_id", "role_id"}]` | Turned into `project_members` rows when the invite is accepted. Editable while the invite is pending. |
| `invited_by` | The admin who sent it | Shown in the pending list. |
| `expires_at` | When the link stops working | An expired invite can be sent again. |
| `accepted_at` | When it was used | Accepted invites leave the pending list. |
| `revoked_at` | When an admin revoked it | Revoked links no longer work (also through Claude's `revoke_invite`). |

### `api_tokens`

Personal API tokens, used by Claude Code (MCP) and scripts.

| Column | Meaning | Where it is used |
|---|---|---|
| `user_id` | Owner; the token acts as this person, with their permissions | Every API call made with a token. |
| `name` | Label, for example "Claude Code" | **Profile › API tokens.** |
| `prefix` | The first few characters, shown so people can tell tokens apart | Token list. |
| `token_hash` | Hash of the token; the token is shown once and never stored | Checked on every request with `Authorization: Bearer`. |
| `scope` | `read` or `write` | Read-only tokens can't change anything. |
| `expires_at` | 30, 90 or 365 days after creation | Expired tokens are refused. |
| `last_used_at` | Last request made with it | "Last used" in the token list. |
| `revoked_at` | When it was revoked | Revoked tokens are refused. |
| `rate_window` | The minute (Unix time ÷ 60) that `rate_count` counts | Rate limit in `_token_auth` (`api/app/core/tenancy.py`). |
| `rate_count` | Requests made with the token in that minute | One atomic `UPDATE … RETURNING` per request; over 600 a minute gives 429 with `Retry-After`. Starts again at 1 when the minute changes, so nothing needs cleaning up. The same statement writes `last_used_at` at most once a minute. |
| `created_at` | Standard | Token list. |

### `sessions`

Browser sign-ins (moved from Redis on 2026-12-07). **No row-level security and no access for the app's restricted database user:** a session is read before the org is known, so only the owner connection touches it (`api/app/core/security.py`).

| Column | Meaning | Where it is used |
|---|---|---|
| `id_hash` | SHA-256 of the cookie value; the cookie itself is never stored | Looked up on every browser request. |
| `user_id` | Who is signed in | Loaded on every request; deleting all rows for a user signs them out everywhere (password change, deactivation). Removed with the user (`ON DELETE CASCADE`). |
| `org_id` | Their organisation | Sets `app.org_id` for row-level security on the request. |
| `created_at` | When they signed in | Not shown yet. |
| `last_seen_at` | Last time the expiry was pushed forward | Sliding expiry is written at most once a minute, not on every click. |
| `expires_at` | 14 days after `last_seen_at` | Expired rows are refused, and the worker deletes them hourly (`expire_sessions`). |

## 2. Test case repository

### `test_suites`

Top-level folders of test cases (the left-hand tree on **Test cases**).

| Column | Meaning | Where it is used |
|---|---|---|
| `project_id` | Its project | Tree, run creation (choose by suite), filters, dashboards (failure rate and automation by suite). |
| `name`, `description` | Shown in the tree and the suite editor | Case list, CSV export, PDF report, Claude (`list_suites`). |
| `position` | Order in the tree | Drag to reorder. |
| `created_by`, `created_at`, `updated_at` | Standard | Not shown. |
| `deleted_at` | Soft delete | Deleting a suite also soft-deletes its sections and cases. |
| `deleted_batch` | Shared id for everything deleted in one action | Restoring the suite from the recycle bin brings back exactly the sections and cases deleted with it. |

### `sections`

Folders inside a suite. Every test case lives in one section.

| Column | Meaning | Where it is used |
|---|---|---|
| `project_id`, `suite_id` | Where it lives | Tree, run creation by section, the run's section filter, "breakdown by section" on the run dashboard and PDF. |
| `name`, `description`, `position` | Same as on suites | Tree, case list, CSV. |
| `created_by`, `created_at`, `updated_at`, `deleted_at`, `deleted_batch` | Same as on suites | Same as on suites. |

### `test_case_types`

The list of case types (Functional, Regression and so on), set in **Admin › Case types**.

| Column | Meaning | Where it is used |
|---|---|---|
| `name` | Type name | Case editor, case list filter, run creation filter, "cases by type" on the dashboard, CSV. |
| `position` | Order in dropdowns | Admin › Case types. |
| `is_active` | `false` = hidden from pickers | Old cases keep their type. |

### `test_cases`

The **current** state of each test case. The text that changes between versions (preconditions and steps) lives in `test_case_versions`.

| Column | Meaning | Where it is used |
|---|---|---|
| `project_id`, `section_id` | Where it lives | Tree and filters. Moving a case changes `section_id`. |
| `number` | Gives the key MM-12 | Everywhere a case is shown; search; Claude `get MM-12`. |
| `title` | Case title | Lists, runs, search, reports, CSV. |
| `type_id` | Its case type | Type filter and dashboards. |
| `priority` | `low`, `medium`, `high` or `critical` | Priority filter and "cases by priority". |
| `estimate_minutes` | Expected time to run it | Run dashboard "estimate" and the planned-vs-actual chart. |
| `external_id` | Your own ID (for example from a spreadsheet), unique per project | Case editor, search, CSV import matching. Not versioned. |
| `refs` | List of references: requirement keys or ticket IDs | Case editor "References"; searchable. |
| `automation_id` | ID of the automated test, unique per project | Case editor, search. Not versioned. |
| `is_automated` | Automated: Yes/No | Automated filter, bulk edit, "% automated" on the dashboard and Overview, CSV. Not versioned. |
| `user_story` | Ticket ID or link | Case editor (a link opens in a new tab), search, CSV. Not versioned. |
| `field_set_id` | Which field set's custom fields the form shows | Case editor. Not versioned. |
| `custom_values` | JSON `{field_id: value}` of the **current** version | A copy kept here so the case list can filter by custom fields quickly. |
| `position` | Order inside its section | Drag to reorder. |
| `version_no` | Current version number | "v3" in the case pane; goes up on each content save. |
| `created_by`, `updated_by` | Who created it and who saved it last | Case details pane. |
| `created_at`, `updated_at` | Standard | Case details pane. |
| `deleted_at`, `deleted_batch` | Soft delete, single or as part of a suite or section | Recycle bin. |

### `test_case_versions`

A frozen copy of a case each time its content is saved. Runs point to the version they used.

| Column | Meaning | Where it is used |
|---|---|---|
| `case_id`, `version_no` | Which case, which version | **History** tab and **Compare** (two versions side by side). |
| `title` | Title in that version | History, and run cases show the title they were run with. |
| `preconditions` | Rich text (HTML) | Case pane, run case pane. |
| `steps` | JSON list `[{"step": "...", "expected": "..."}]` | Steps grid in the editor and the run case pane; one row per step in CSV. |
| `type_id`, `priority`, `estimate_minutes` | Values in that version | History, Compare. |
| `custom_values` | Custom field values in that version | History, Compare, run case pane. |
| `created_by`, `created_at` | Who saved this version, and when | History tab. |

## 3. Test runs and results

### `result_statuses`

The statuses a result can have. Each organisation has 5 built-in statuses and up to 5 custom ones (**Admin › Statuses**).

| Column | Meaning | Where it is used |
|---|---|---|
| `slot` | 1 to 5 built-in, 6 to 10 custom; unique per organisation | Adding a custom status takes the next free slot. |
| `system_key` | Fixed meaning: `untested`, `passed`, `failed`, `blocked`, `retest`, or `custom6` to `custom10` | **All metrics use this, never the name**, so renaming "Passed" doesn't break % passed. Also drives auto-issue on Failed and requirement status. |
| `name` | Display name, can be renamed | Result buttons, status filters, charts, Claude (`add_results status="Passed"`). |
| `color` | Hex colour | Status pills, charts, the PDF status bar. |
| `is_final` | Counts towards % complete | Run progress, plan progress, burndown. Fixed for built-ins; a checkbox for custom ones. |
| `is_active` | `false` = deactivated custom status | Hidden from pickers, filters and Claude; old results still show it. |
| `position` | Order of buttons and legends | Drag order in Admin › Statuses. |

### `test_runs`

A test run (MM-R3): a snapshot of chosen cases to execute.

| Column | Meaning | Where it is used |
|---|---|---|
| `project_id`, `number` | Project, and the key MM-R3 | Runs list, search, Claude. |
| `name`, `description` | Shown on the run page | Run header, Details tab, PDF report. |
| `deadline` | Due date | Runs list ("overdue" in red), burndown ideal line, dashboard overdue counts, Overview. |
| `plan_id` | The test plan it belongs to, if any | Plan page; "only runs not in a plan" filter. |
| `selection_mode` | `all`, `filter` or `manual` | How cases were chosen; Details tab. |
| `selection_filter` | JSON of the filter used (suites, sections, types, priorities) | Details tab ("Chosen by filter: …"). Applied once, at creation. |
| `is_locked` | Locked runs accept no new results, assignments or selection changes | Lock/Unlock in the run header, Claude `lock_run`. |
| `locked_by`, `locked_at` | Who locked it and when | Details tab. |
| `created_by`, `created_at` | Standard | Details tab; the burndown starts at `created_at`. |
| `updated_at` | Standard | Not shown. |
| `deleted_at` | Soft delete | Recycle bin. |

### `run_cases`

One test case inside one run. This table is the run's case list.

| Column | Meaning | Where it is used |
|---|---|---|
| `run_id` | The run | Run page Cases tab. |
| `case_id` | The test case | The key and links back to the repository. |
| `case_version_id` | **The case version this run uses** | The run shows the steps as they were when the case was added, even if the case is edited later. |
| `assignee_id` | Who should run it | Assign / bulk assign, "Assigned to me", My Work, workload chart, notification to the assignee. People without Test case › View see only the cases assigned to them. |
| `status_id` | **Current** status (latest result, or Untested) | Status filter, progress bars, every run and plan metric. Kept here so lists don't scan all results. |
| `last_result_at` | When the latest result was recorded | Sorting, the "last result" column, burndown. |
| `position` | Order inside the run | Run case list order. |
| `added_at` | When the case joined the run | Selection changes, burndown. |

### `results`

One recorded result. A run case can have many; the newest one sets `run_cases.status_id`.

| Column | Meaning | Where it is used |
|---|---|---|
| `run_case_id` | Which case in which run | Result history in the run case pane. |
| `status_id` | The status recorded | History, trend dots (last results), results-per-day chart, flaky detection, execution matrix. |
| `comment` | Rich text (HTML) | History; failed and blocked cases in the PDF report (as plain text). |
| `time_spent_min` | Minutes spent | Run dashboard "time spent", workload, planned-vs-actual; hidden from people without Dashboard › View, except their own. |
| `custom_values` | JSON of custom result fields | Result form and history. |
| `created_by` | Who recorded it | History, workload, Overview People table. |
| `created_at`, `updated_at` | When recorded, and edited | History, "latest results", dashboard date ranges. |

## 4. Test plans, issues and requirements

### `test_plans`

Groups up to 50 runs for a release (MM-P1).

| Column | Meaning | Where it is used |
|---|---|---|
| `project_id`, `number` | Project, and the key MM-P1 | Plans list, search, Claude. |
| `name`, `description` | Shown on the plan page | Plans list, plan header. |
| `created_by`, `created_at`, `updated_at` | Standard | Plans list. |
| `deleted_at` | Soft delete | Recycle bin; its runs stay but lose the plan. |

The runs themselves point to the plan through `test_runs.plan_id`.

### `issues`

A slim bug tracker (MM-I1). Azure DevOps stays the team's real tracker.

| Column | Meaning | Where it is used |
|---|---|---|
| `project_id`, `number` | Project, and the key MM-I1 | Issues list, search, Claude. |
| `title` | Issue title | List, panel, search, PDF report. |
| `description` | Rich text (HTML) | Issue panel; searched with HTML tags ignored. |
| `status` | `new`, `in_progress`, `blocked`, `resolved` or `closed` | Status filter; open-issue counts on dashboards and the Overview. Resolved and Closed ask for a comment. |
| `priority` | `low`, `medium`, `high` or `critical` | Priority filter and sorting. |
| `assignee_id` | Who works on it | Assignee filter, My Work, notification. |
| `reporter_id` | Who raised it | Reporter filter, panel. |
| `due_date` | Due date | Panel, list. |
| `estimate_minutes` | Expected effort (4E) | Panel and the "Estimate / spent" column. |
| `time_spent_minutes` | Effort so far (4E) | Panel and the "Estimate / spent" column. |
| `created_at`, `updated_at` | Standard | List sorting. |
| `deleted_at` | Soft delete, also bulk delete | Recycle bin. |

### `issue_events`

The **History** tab of an issue.

| Column | Meaning | Where it is used |
|---|---|---|
| `issue_id` | The issue | History tab. |
| `actor_id` | Who did it | "Tess changed the status…". |
| `kind` | `created`, `updated`, `status`, `linked` or `unlinked` | Picks the sentence shown. |
| `data` | JSON of what changed, for example `{"time_spent_minutes": 45}` | Turned into text such as "changed the time spent to 45m". |
| `created_at` | When | History order. |

### `result_issues`

Link: "this result raised this issue". The primary key is `result_id` + `issue_id`.

| Column | Meaning | Where it is used |
|---|---|---|
| `result_id`, `issue_id` | The pair | "Add issue" on a result, auto-issue on Failed, Claude `link_issue`. The issue panel lists the results it came from; the PDF lists issues under failed cases. |
| `created_by`, `created_at` | Who linked them, and when | Not shown. |

### `requirements`

A requirement (MM-Q1) that test cases cover.

| Column | Meaning | Where it is used |
|---|---|---|
| `project_id`, `number` | Project, and the key MM-Q1 | Requirements page, search, Claude. |
| `name` | Title | List and panel. |
| `description` | Rich text | Panel; searched with HTML tags ignored. |
| `external_id` | Your own ID | Panel, search. |
| `tags` | List of labels | Tag filter. |
| `created_by`, `created_at`, `updated_at` | Standard | Panel. |
| `deleted_at` | Soft delete | Recycle bin. |

A requirement's status (Not tested, In progress, Passed, Failed, Blocked) is **not stored**. It is worked out each time from the latest results of its linked cases.

### `requirement_cases`

Link: "this test case covers this requirement". The primary key is `requirement_id` + `case_id`.

| Column | Meaning | Where it is used |
|---|---|---|
| `requirement_id`, `case_id` | The pair | Requirement panel (linked cases), "only without test cases" filter, coverage card on the dashboard, Claude `link_cases_to_requirement`. |

## 5. Custom fields and CSV import

### `custom_fields`

Extra fields defined in **Admin › Custom fields**.

| Column | Meaning | Where it is used |
|---|---|---|
| `entity` | `case` or `result` | Whether it appears in the case editor or the result form. |
| `type` | One of 10 types: text, number, dropdown, multi-select, date, checkbox and others | Which input is shown, and how values are validated. |
| `name`, `description` | Label and help text | Forms, list columns, CSV headers. |
| `options` | JSON, for example the dropdown choices | Dropdown and multi-select inputs. |
| `required` | Must be filled in | Validation on save and on CSV import. |
| `position` | Order in the form | Admin › Custom fields. |
| `project_ids` | Projects it applies to; empty means all | Hides the field in other projects. |
| `is_active` | `false` = hidden from forms | Old values are kept. |
| `created_at`, `deleted_at` | Standard, soft delete | Admin page. |

The **values** are not stored here. They sit in `custom_values` on `test_cases`, `test_case_versions` and `results`, keyed by the field's `id`.

### `field_sets` and `field_set_fields`

A named group of custom fields, so different kinds of case show different fields (**Admin › Field sets**).

| Table.column | Meaning | Where it is used |
|---|---|---|
| `field_sets.name` | Set name | Admin › Field sets, case editor. |
| `field_sets.created_at`, `deleted_at` | Standard | Admin page. |
| `field_set_fields.field_set_id`, `field_id` | Which fields are in which set | The case editor shows only the fields of the case's field set (`test_cases.field_set_id`). |

### `import_mappings`

Saved column mappings for CSV import, so the next import of the same spreadsheet needs no re-mapping.

| Column | Meaning | Where it is used |
|---|---|---|
| `project_id`, `name` | Which project, and the label | "Use saved mapping" in the import wizard. |
| `mapping` | JSON: CSV column → TestHub field | Applied when the import runs. |
| `created_by`, `created_at` | Standard | Not shown. |

## 6. Comments and notifications

### `comments`

Comments on test cases, runs, issues and requirements, with one level of replies.

| Column | Meaning | Where it is used |
|---|---|---|
| `project_id` | The project | Permission checks; activity. |
| `owner_type`, `owner_id` | What it is attached to (`case`, `run`, `issue`, `requirement`) | The Comments section on each of those. Claude `list_comments` and `add_comment`. |
| `parent_id` | The comment it replies to, or empty | Shows replies under their comment. |
| `body` | Rich text (HTML), may contain @mentions | The comment. |
| `author_id` | Who wrote it | Name and avatar. Only the author can edit; the author or an admin can delete. |
| `created_at`, `edited_at` | Posted, and last edited | "edited" label. |
| `deleted_at` | Soft delete | A deleted comment that has replies shows "This comment was deleted." |

### `comment_mentions`

Link: "this comment @mentions this person". The primary key is `comment_id` + `user_id`.

| Column | Meaning | Where it is used |
|---|---|---|
| `comment_id`, `user_id` | The pair | Creates a mention notification once per person, including when a mention is added by editing. |

### `notifications`

One item in someone's bell.

| Column | Meaning | Where it is used |
|---|---|---|
| `user_id` | Who it is for | The bell and Claude `my_notifications`. |
| `project_id` | Project it relates to | Link target. |
| `kind` | `mention`, `run_assigned` or `issue_assigned` | Icon and sentence; also which email preference applies. |
| `actor_id` | Who caused it | "Lee mentioned you". |
| `payload` | JSON: what to open (keys, titles, ids) | Clicking the notification opens the item. |
| `created_at` | When | Order; `latest_at` in the 30-second summary poll. |
| `read_at` | Empty = unread | Unread count on the bell; set when clicked or on "Mark all read". |

## 7. Audit, files, background jobs and keys

### `activity_log`

Every change in the organisation: who did what, when.

| Column | Meaning | Where it is used |
|---|---|---|
| `project_id` | Project, or empty for org-level changes | Project activity feed on the Dashboard. |
| `actor_id` | Who did it | Person filter; the recycle bin's "deleted by". |
| `action` | For example `case.updated`, `issue.deleted`, `cases.bulk_update`, `statuses.created` | **Admin › Audit log** action and area filters; the recycle bin finds `*.deleted` entries here. |
| `entity_type`, `entity_id` | What was changed | Links from the audit log; recycle bin. |
| `diff` | JSON of what changed (before and after) | Audit log detail; audit CSV export. |
| `at` | Exact time (keeps order inside one save) | Date filters and order. |

### `attachments`

Uploaded files. The bytes live in Azure Blob Storage (Azurite locally); this table holds only the details.

| Column | Meaning | Where it is used |
|---|---|---|
| `owner_type`, `owner_id` | `case`, `result` or `issue`, and its id | The Files section of each. At most 20 files per case, 10 per result and 5 per issue. |
| `blob_path` | Where the file is stored, unique | Downloads redirect to a short-lived link to this path; purge deletes the blob. |
| `filename`, `size`, `mime` | File name, bytes and type | File list; checked against the 25 MB limit. |
| `created_by`, `created_at` | Who uploaded it, and when | File list. |
| `deleted_at` | Soft delete | Removing a file; purging its owner from the recycle bin deletes the blob too. |

### `jobs`

Background work run by the worker container (there is no message queue; this table is the queue).

| Column | Meaning | Where it is used |
|---|---|---|
| `project_id` | Project, if any | Admin › Jobs. |
| `kind` | `cases.import`, `email.send`, `run.report_pdf` or `attachments.purge` | Picks the handler in `api/app/core/jobs.py`. |
| `status` | `queued`, `running`, `done` or `failed` | The worker takes `queued` jobs; the web app polls `GET /jobs/{id}`. |
| `progress` | 0 to 100 | Progress bar during a large CSV import. |
| `payload` | JSON input, for example `{"run_id": ...}` | Read by the handler. |
| `result` | JSON output, for example the import summary or `{"blob", "filename"}` of a PDF | Import result screen; the PDF download (`expired: true` after 1 day). |
| `error` | Message when it failed | Toast in the app; Admin › Jobs. |
| `created_by` | Who started it; the job runs with their permissions | Only they (or an admin) can see it or download its file. |
| `created_at`, `started_at`, `finished_at` | Timing | Admin › Jobs; PDF expiry counts from `finished_at`. |

### `key_counters`

The next number for each kind of key. The primary key is `org_id` + `scope_id` + `entity`.

| Column | Meaning | Where it is used |
|---|---|---|
| `scope_id` | Usually the project id (or a fixed id for org-wide counters such as project numbers) | `next_number()` in `api/app/core/keys.py`. |
| `entity` | `case`, `run`, `plan`, `issue`, `requirement` or `project` | Which counter. |
| `next_value` | The next number to hand out | Taken and increased in the same transaction as the insert, so numbers never repeat. If the insert fails, the increase rolls back too, so no number is skipped. Bulk CSV import reserves a block at once. |

## What is not in the database

- **Files** (attachments, PDF reports) are in blob storage; the database holds only their paths.
- **Requirement status, run progress, dashboard numbers and flaky flags** are computed when shown, from `run_cases`, `results` and `result_statuses`.
