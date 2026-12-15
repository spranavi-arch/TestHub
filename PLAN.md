# Tuskr Clone: Feature Breakdown & Build Plan

> Source of truth: the Claude artifact "Tuskr Clone — Feature Breakdown & Build Plan"
> (https://claude.ai/artifact/LC2XkxUXYQnXUtGDfM7dpX). This file mirrors it as of 2026-12-03.
> If the two differ, the artifact wins.

## 1. Overview

We can build a working equivalent of Tuskr in about **24 weeks with 3 engineers**, shipping a usable core (cases, runs, results, roles) at **week 8**.

Tuskr is a cloud test case management tool for QA teams, in the same space as TestRail, Qase and Xray. It has a free tier and competes on price and a clean UI.

**What we clone:** the features, data model and workflows described in Tuskr's public knowledge base, release 2.40 (25 July 2026).

**What we do not clone:** the Tuskr name, logo, screenshots, illustrations, UI artwork, or their documentation and marketing text word for word. Functional behaviour is fair to replicate; brand and copy are not. We pick our own product name and design system.

**How to read this doc:** sections 2 to 4 explain what Tuskr does. Sections 5 to 7 are our technical design. Section 8 is the step-by-step build plan.

---

## 2. Domain model

Everything lives inside a project, and every result traces back to the exact test case version that was run.

```
Organization
└── Project
    ├── Test Suite ── Section ── Test Case ── Test Case Version (immutable)
    │                                              ▲
    ├── Test Plan ── Test Run ── Run Case ─────────┘ (points at the version executed)
    │                               └── Result ── Issue (results link to the issues they found)
    ├── Requirement ── covers many ── Test Cases
    └── Issue
```

- A **run case** is a snapshot: it points at the case version executed, so later edits never rewrite past results.
- **Requirements** cover many cases; **issues** link to the results that found them.
- A **test plan** groups runs, not cases.

---

## 3. Feature breakdown

Tuskr has 14 feature areas. Each one below lists the behaviours we need to match.

### 3.1 Test cases (the repository)
- **Folders:** Project → Test Suite → Section → Test Case. Example: a Tasks suite with sections Scheduling, Import, Export.
- **Steps:** each case has steps, each with an instruction and an expected result.
- **Rich text** with tables, and images pasted from the clipboard or uploaded.
- **Estimated time** per case. The default comes from global settings. It feeds workload charts and planned vs actual reporting.
- **Type** (admin-defined list), **priority**, **custom fields**, **field set**.
- **CSV import and export**, with column mapping, to move cases in from spreadsheets and other tools.
- **External ID** and **Automation ID** per case, each unique within the project. The Automation ID is kept for automation results once integrations are picked up again (not planned yet).
- **Files:** attachments on a case (up to 20, 25 MB each). Not versioned.
- **References:** links to requirements and external IDs (e.g. Jira keys) for traceability.
- **Editor:** pick suite and section, creating either from the form; Reset; Save & Add Another.
- **Comments:** threaded discussions with @mentions.
- **Version history:** every edit is kept, with an audit trail.
- **Permissions:** Test Case > View, Add & Edit, Delete.

### 3.2 Test runs (execution)
A run follows three steps: select cases, assign them to testers, then testers execute and record results.
- **Case selection:** all cases, cases matching a filter, or a hand-picked set.
- **Deadline:** optional, but it draws the ideal line on the burndown chart.
- **Assignment:** per case, plus bulk assign. Testers filter to "assigned to me".
- **Results:** status, comment, actual time spent, custom fields, attachments, linked issues. A case can have many results over time; the latest one is its current status.
- **Bulk add result:** mark many cases with the same status at once.
- **Run dashboard:** progress bar coloured by status, burndown chart (ideal vs remaining), and a workload chart of cases and estimated effort per tester.
- **Lock run:** freezes it so no results or case changes can be made.
- **PDF status report** export for stakeholders.
- **Delete** moves the run to the recycle bin.

### 3.3 Result statuses

| Status | Final? | Meaning |
|---|---|---|
| Passed | Yes | The case passed |
| Failed | Yes | The case failed |
| Blocked | Yes | Cannot run due to an incomplete dependency |
| Retest | No | Needs another run, often after a fix |
| Untested | No | Default for every case when a run is created |

- **% complete** = cases with a final status ÷ all cases. 8 final out of 10 = 80%.
- **Custom statuses** (paid plans) work by renaming and activating inactive status slots. Admins can also rename and reorder statuses.

### 3.4 Test plans
- A plan groups **test runs**, not test cases. Up to 50 runs per plan.
- **Fields:** name (e.g. "Sprint 12 Test Plan") and description (goals, scope, release notes). Created from **Project › Test Runs › Create Test Plan**, so plans live under the Test Runs area, not as a separate nav item.
- The run picker can search, filter, and show only runs not yet in a plan. Each row shows the run name and its number of test cases.
- The overview lists the plan's runs with key, name and number of test cases.
- **Plan overview:** total runs, total cases, % complete, % passed, overdue items, and a stacked status bar across all its runs.
- **Actions:** view, duplicate, delete.
- The marketing site also mentions reusable templates for recurring runs.

### 3.5 Issue tracking (built-in bug tracker)
- **Fields:** auto key, title, rich-text description, assignee (project members only), priority (Critical, High, Medium default, Low), reported by (required), due date, up to 5 attachments, custom fields, estimated time, time spent.
- **Statuses:** New, In Progress, Resolved, Blocked, Closed. A status change opens a resolution form with a comment.
- **History tab:** creation, every status change, resolutions, comments, with user and timestamp.
- **List:** search on title, description and key; filter by status, priority, assignee, reporter; sort by key, title, priority, due date; side-panel detail view; bulk delete.
- **Link to results:** "Add Issue" on a failed or blocked result creates an issue already linked to it. Tuskr's docs say a Failed result creates a linked issue automatically.

### 3.6 Requirements (traceability)
- **Fields:** auto key (e.g. Q-24), name, tags, rich-text description, External ID (unique within the project), linked test cases.
- **Status** is derived from the latest results of the linked cases.
- **Detail view:** linked cases with a trend indicator for how each has performed recently.
- **Filters:** free-text search and tag chips that combine.
- **Empty list:** a Create Requirement button, under a dismissible help banner.
- **AI Analyze:** reviews the requirement and its cases, then flags gaps in coverage.

### 3.7 Reports
- **Bar, Line, Pie:** pick an X-axis dimension, one or more Y-axis metrics, sort, limit, and whether to include blank labels.
- **Tabular:** pick the entity (e.g. test cases), columns, group-by, sort.
- **Matrix:** (a) test execution matrix over the last N runs with a failure threshold, which surfaces flaky tests; (b) requirement traceability matrix.
- **Failure rate:** cases that failed at least N times.
- **Filters** on every report. Reports are saved per project and reusable.
- **Global reports:** cross-project comparison and resource utilisation for the whole organisation.

### 3.8 Roles and permissions
- A role is a named set of permissions. A user gets **one role per project**, so Joe can be Tester in P1 and Lead in P2.
- **Permission areas:** Project, Test Case, Test Run, Dashboard, Issues, Requirements, Reports. Each has View, Add & Edit, Delete.
- **Seeded roles:** Tester (view only, can add results) and Lead (adds dashboard and edit rights). Tuskr's role list also shows a third role, **Manager**; it isn't confirmed whether that one is seeded or was created by a user.
- **Roles page:** master–detail. The role list is on the left and the permission grid on the right, with **Reset** and **Save**. **View** appears ticked and locked (greyed out), so a role can always view the areas it has.
- **Administrator** is an org-level flag, separate from project roles.

### 3.9 Administration
- **Users:** invite, deactivate, set admin flag.
- **Custom fields:** attach to test cases, results or issues. Types: Checkbox, Date, Dropdown, Integer, Multi-select, Steps (instructions only, or instructions + expected result), single-line text, multi-line text (plain or rich), URL, User. Global by default or limited to chosen projects. Required flag and reorder.
- **Field sets:** named groups of custom fields. Picking "API" on a case prompts for API URL, Username and Password.
- **Test case types:** admin-managed list.
- **Result statuses:** rename, activate, reorder.
- **Global settings:** default estimated time and similar defaults.
- **SSO:** SAML.
- **Audit logs:** who did what, when.
- **Recycle bin:** restore or permanently delete anything soft-deleted.
- **Also in the admin menu:** Jobs (likely the status of background jobs such as imports and exports), Subscription (plan and billing), Migrate (import from other tools), plus Invite and Integrations shortcuts.

### 3.10 Webhooks
- POSTs result JSON to your URL when a result is created, updated or deleted.
- On create, the receiver may reply `{"issueIds": [...]}`. Those external issue IDs are saved on the result. This is how most tracker integrations work.
- Attempt log with the posted payload, manual retry, kept 30 days.
- Optional email to admins on failure. Webhooks that keep failing are deactivated.

### 3.11 Automation: CLI and API
- **REST API** with token auth covering projects, suites, sections, cases, runs, results, plans, issues, requirements.
- **CLI** (npm package) command `import-junit-xml`: finds the run by ID, name or external ID, or creates it. Creates missing suites, sections and cases from the XML. Uploads results and attachments. Accepts a rules JSON to set case fields declaratively. Can email people when done.
- **Playwright and Cypress reporters** are built on the same import.
- Projects and runs carry an **external ID** and **automation ID** so CI can address them.

### 3.12 Integrations
- **Issue trackers:** Jira (native and via Make.com), Azure DevOps, GitHub, GitLab, Linear, Asana, ClickUp, Monday, Trello, Redmine, Shortcut, Zoho Projects.
- **Chat:** Slack, Microsoft Teams, Google Chat. Also Zapier.
- Most are built on webhooks plus small recipes, not one deep native integration per tool. We copy that approach.

### 3.13 AI assistant
Natural-language prompts that call the product's own actions. Tuskr uses OpenAI; we would route through LiteLLM.
- **Create cases:** suggests title, steps, suite and section, custom fields.
- **Bulk modify cases:** "tag all cases that failed 2+ times in the last 5 runs as Flaky".
- **Build smart runs:** "all failures from the last 2 runs plus Critical cases".
- **Analyse and chart:** compare runs, execution matrix, weekly failure rate by suite.

### 3.14 Collaboration and extras
- **My Work:** my active runs, my testing queue, unread messages.
- **Navigation:**
    - **Sidebar (collapsible):** My Work, a current-project switcher, the project items (Dashboard, Requirements, Test Cases, Test Runs, Reports, AI Assistant), General (All Projects, Global Reports) and Admin.
    - **Top bar:** search (Ctrl K), Create, Feedback, Help Center and the user menu.
- **Notifications:** @mentions in-app and by email.
- **Activity stream** per project, filterable.
- **Shareable calendar** of run deadlines and milestones. *(TestHub: future scope, decided 2026-12-04.)*
- **Client portal:** limited external access to results and reports.
- **Time and expense tracking:** timesheets with multi-level approvals.
- **Multilingual UI** and a mobile-friendly web app.

---

## 4. Tricky behaviours checklist

These nine rules are easy to miss and change how the product feels. Each needs an explicit test.

1. **Filter selection is a snapshot.** A run built from a filter does not pick up cases added later. A user must reopen the run and re-save "Change Selection".
2. **Cases with results stay in the run.** A case cannot be removed from a run while it has results there. Delete its results first.
3. **Only the author edits a result.** Not even administrators can change or delete someone else's result.
4. **Testers record results only on cases assigned to them** (changed 2026-12-08; it was "Test Run > View lets a user add results"). With Test Run > View a tester sees the whole run, including who each case is assigned to, but records results only on their own cases. Test Run > Edit (Leads and admins) records on any case, including unassigned ones. Testers don't create runs or assign cases. The API enforces this, so the web app, the extension and Claude all follow it.
5. **Dashboard > View exposes others' time.** It also lets the user see time logged by other people.
6. **Need-to-know testers.** A role without Test Case > View sees only the cases assigned to them in runs. This is the external-consultant mode.
7. **% complete uses the final flag, not the status name.** Custom statuses inherit final or non-final from their slot.
8. **Locked runs refuse every write:** results, assignment, case selection, run edits.
9. **A result snapshots its case.** If a case is edited after it was run, the run still shows the version that was executed. We store `case_version_id` on each run case.

---

## 5. Architecture and tech stack

We build a single **FastAPI** service on **Azure Container Apps**, with a queue-driven worker for slow jobs; Claude connects through an MCP server. This reuses the stack the Lexee team already runs, so there is little new infrastructure to learn.

- The web app, CLI and AI assistant all call the same API, so permissions are enforced in one place.
- Webhooks, CSV and JUnit imports, PDF reports and email run in the worker, keeping API responses fast.

| Layer | Choice | Reason |
|---|---|---|
| Frontend | React + TypeScript + Vite, TanStack Query and Table, TipTap editor, Recharts | Fast tables and a solid rich-text editor |
| Backend | FastAPI, SQLAlchemy 2 (async), Alembic, Pydantic v2 | Team's existing strength |
| Database | Azure Database for PostgreSQL Flexible Server | RLS for tenancy, jsonb + GIN for custom fields |
| Queue and worker | A `jobs` table in Postgres, claimed with `FOR UPDATE SKIP LOCKED`, and one worker container | No extra service to pay for or run; a job is saved in the same transaction as the change that caused it. Decided 2026-12-03 instead of Azure Service Bus, which is only worth it at far higher volume (swap the `enqueue()` adapter if that day comes) |
| Files | Azure Blob Storage with SAS upload URLs | Browser uploads straight to storage |
| Sessions and rate limits | Postgres (`sessions` table; a per-minute counter on `api_tokens`) | Decided 2026-12-07: Redis removed. One service fewer to run and pay for (no Azure Cache for Redis), and sign-ins survive restarts. Writes are throttled to at most one a minute per browser. |
| Auth | Sessions + hashed API tokens (Phase 3); SSO later | Same API for UI and automation |
| PDF | WeasyPrint in the worker (decided 2026-12-04; Playwright rejected) | HTML template rendered to PDF, no browser needed |
| AI | Claude through the MCP server (re-planned 2026-12-04; no built-in AI assistant) | People use Claude Code, later Claude Desktop and claude.ai, with their own permissions |
| Email | SendGrid over SMTP (decided 2026-12-07: the company already uses it in another project) | Notifications and invites. TestHub gets its own restricted API key (Mail Send only), a verified sender on the company domain, and click tracking off so invite links reach people unchanged. No code change: only the `SMTP_*` settings |
| Observability | Log Analytics + Grafana | Existing dashboards and alerts |
| CLI | Node + TypeScript npm package | Matches how JS test frameworks install tools |

---

## 6. Database schema

The schema needs about **30 Postgres tables**. Every tenant table carries `org_id`, protected by row-level security. All primary keys are UUIDs. All deletable rows carry `deleted_at` for the recycle bin.

### Identity and access

| Table | Key columns | Notes |
|---|---|---|
| organizations | id, name, slug, plan, settings jsonb | settings holds the default estimate and similar |
| users | id, org_id, email, name, is_admin, is_active, locale, sso_subject | |
| roles | id, org_id, name, permissions text[] | e.g. `test_case.view`, `test_run.edit` |
| project_members | project_id, user_id, role_id | one role per user per project |
| api_tokens | id, user_id, token_hash, last_used_at | |
| sso_configs | org_id, idp_metadata_xml, enforced | SAML |

### Repository

| Table | Key columns | Notes |
|---|---|---|
| projects | id, org_id, key, name, external_id, automation_id | key prefixes case keys, e.g. LEX |
| test_suites | id, project_id, name, position | |
| sections | id, suite_id, name, position | |
| test_cases | id, project_id, section_id, key, title, type_id, priority, estimate_minutes, external_id, automation_id, field_set_id, current_version_id | external_id and automation_id unique per project, ignoring case and deleted cases |
| test_case_versions | id, case_id, version_no, title, preconditions, steps jsonb, custom_values jsonb, created_by, created_at | immutable; every edit adds a row |
| test_case_types | id, org_id, name, position | |
| requirements | id, project_id, key, name, description, external_id, tags text[] | external_id unique per project |
| requirement_cases | requirement_id, case_id | many-to-many |
| case_references | case_id, ref_type, ref_value | external links such as Jira keys |

### Execution

| Table | Key columns | Notes |
|---|---|---|
| test_plans | id, project_id, name, description | |
| test_runs | id, project_id, plan_id, key, name, deadline, selection_mode, selection_filter jsonb, is_locked, external_id, created_by | selection_mode: all, filter, manual |
| run_cases | id, run_id, case_id, case_version_id, assignee_id, current_status_id | the snapshot of a case inside a run |
| results | id, run_case_id, status_id, comment, time_spent_min, custom_values jsonb, external_issue_ids text[], created_by, created_at | append-only per run case |
| result_statuses | id, org_id, slot, name, color, is_final, is_active, position | fixed slots, renamed per org |

### Issues, config and platform

| Table | Key columns | Notes |
|---|---|---|
| issues | id, project_id, key, title, description, status, priority, assignee_id, reporter_id, due_date, estimate_min, spent_min, custom_values jsonb | |
| issue_events | id, issue_id, kind, from_value, to_value, comment, actor_id, at | the history tab |
| result_issues | result_id, issue_id | link a result to an issue |
| custom_fields | id, org_id, entity, type, name, options jsonb, required, position, project_ids uuid[] | entity: case, result, issue |
| field_sets | id, org_id, name; field_set_fields(field_set_id, field_id) | |
| attachments | id, org_id, owner_type, owner_id, blob_path, filename, size, mime | stored in Blob storage |
| comments | id, owner_type, owner_id, body, author_id, parent_id | threaded |
| notifications | id, user_id, kind, payload jsonb, read_at | |
| activity_log | id, org_id, project_id, actor_id, action, entity_type, entity_id, diff jsonb, at | feeds both the activity stream and the audit log |
| webhooks | id, org_id, url, secret, events text[], is_active, email_on_fail | |
| webhook_attempts | id, webhook_id, payload jsonb, status_code, response, attempted_at | purged after 30 days |
| saved_reports | id, project_id, name, output_type, config jsonb | |
| key_counters | project_id, entity, next_value | gap-free keys like LEX-142 |

Custom field values live in jsonb keyed by field id, with a GIN index for filtering. This avoids a slow entity-attribute-value table and is simple to validate in Pydantic.

---

## 7. REST API surface

The UI, the CLI and the AI assistant all use one versioned API under `/api/v1`. Auth is a session cookie for the UI and a bearer token for the API. Lists are cursor-paginated and accept `filter`, `sort` and `fields`.

| Area | Endpoints |
|---|---|
| Auth | `POST /auth/login`, `POST /auth/sso/acs`, `POST /auth/logout`, `GET /me` |
| Projects | `GET/POST /projects`, `GET/PATCH/DELETE /projects/{id}`, `PUT /projects/{id}/members` |
| Suites and sections | `GET/POST /projects/{id}/suites`, `PATCH/DELETE /suites/{id}`, `POST /suites/{id}/sections`, `PATCH/DELETE /sections/{id}`, `POST /sections/reorder` |
| Test cases | `GET/POST /projects/{id}/cases`, `GET/PATCH/DELETE /cases/{id}`, `GET /cases/{id}/versions`, `POST /cases/bulk-update`, `POST /projects/{id}/cases/import`, `GET /projects/{id}/cases/export` |
| Test runs | `GET/POST /projects/{id}/runs`, `GET/PATCH/DELETE /runs/{id}`, `POST /runs/{id}/selection`, `POST /runs/{id}/assign`, `POST /runs/{id}/lock`, `POST /runs/{id}/unlock`, `GET /runs/{id}/dashboard`, `GET /runs/{id}/report.pdf` |
| Results | `GET /runs/{id}/cases`, `POST /run-cases/{id}/results`, `POST /runs/{id}/results/bulk`, `PATCH/DELETE /results/{id}` |
| Plans | `GET/POST /projects/{id}/plans`, `GET/PATCH/DELETE /plans/{id}`, `POST /plans/{id}/duplicate` |
| Issues | `GET/POST /projects/{id}/issues`, `GET/PATCH/DELETE /issues/{id}`, `POST /issues/{id}/transition`, `POST /results/{id}/issues` |
| Requirements | `GET/POST /projects/{id}/requirements`, `GET/PATCH/DELETE /requirements/{id}`, `POST /requirements/{id}/analyze` |
| Reports | `GET/POST /projects/{id}/reports`, `POST /reports/{id}/execute`, `GET /org/reports/global` |
| Automation | `POST /automation/junit` (multipart XML + attachments + rules JSON) |
| Admin | `/admin/users`, `/admin/roles`, `/admin/custom-fields`, `/admin/field-sets`, `/admin/case-types`, `/admin/result-statuses`, `/admin/webhooks`, `/admin/sso`, `/admin/audit-log`, `/admin/recycle-bin` |
| Collaboration | `GET/POST /{entity}/{id}/comments`, `GET /me/work`, `GET /me/notifications`, `GET /projects/{id}/activity` |
| AI | `POST /ai/chat` (streamed; tool calls run against the endpoints above with the user's permissions) |
| Files | `POST /attachments` (returns a signed upload URL), `GET /attachments/{id}` |

---

## 8. Step-by-step build plan

The plan has **six phases** (re-planned 2026-12-04, see below). Each phase ends at a gate with clear exit criteria. Estimates assume 2 backend engineers, 1 frontend engineer, and part-time design and QA; adjust them to the real team. A phase starts only after the previous gate passes. The numbered steps below are the work inside each phase, in build order.

| Phase | Weeks | Gate |
|---|---|---|
| 0. Foundations | 1–2 | A: sign up, project, invite with role, roles enforced |
| 1. Core MVP | 3–8 | B: internal pilot regression cycle |
| 2. Depth | 9–14 | C: a second internal team runs a full cycle with Phase 2 features |
| 3. API tokens and MCP | 1–2 | D: Claude Code reads and changes TestHub within the user's permissions |
| 4. Claude parity, reports and product gaps | 4–5 | E: overview, CSV export, PDF and search in use by the QA team |
| 5. Go live | 3–4 | F: hosted on Azure (public, protected by sign-in), backed up, load-tested, connector in claude.ai |

### Status (as of 2026-12-04)

| Phase | Status |
|---|---|
| 0. Foundations | **Done.** Gate A passed on 2026-12-03: 55 API tests, plus browser checks of the full invite flow and of adding a member to a second project with a different role. |
| 1. Core MVP | **In progress** (started 2026-12-03), in three slices: 1A repository and CSV import (**done**, commit 4126f67), 1B runs and execution (**done**, commit bb707f1; adds the Trend column, result files, Admin › Statuses and Settings), 1C run dashboard, My Work, onboarding questions and checklist, master–detail Roles, editing pending invites (**done**, commit 4ac613a; Gate B rehearsal passes in the browser). Gate B with the QA team runs alongside Phase 2. |
| 2. Depth | **Done** (2026-12-03 to 2026-12-04), in four slices: 2A fields and data (worker, custom fields, field sets, case types, CSV export, full import wizard; **done**, commit 13e1f13), 2B plans, issues and requirements (plans with their own Test Plans sidebar item, slim issues with auto-create setting, requirements, case References; **done**), 2C collaboration and housekeeping (comments with @mentions, notifications in-app and by email with per-kind email settings, version compare, recycle bin restore and purge, audit log with CSV export, activity filters; **done**), 2D dashboards (project Dashboard with tiles, charts with table views and an execution matrix; richer run dashboard, Details tab and section filter; **done**). |
| 3. API tokens and MCP | **Built, awaiting review** (2026-12-04), in two slices: 3A API tokens (Profile › API tokens, read-only or read-and-write, 30/90/365-day expiry, revoke, last used, 600 requests a minute, API docs at /api/docs with Authorize; **built**), 3B MCP server at /api/mcp (official Python MCP SDK 2.3, stateless streamable HTTP, 14 read and 7 write tools that call the REST API as the token's owner, no delete tools; **built**). Gate D passed in real Claude Code on 2026-12-04: it named the right two failures in the last run, created a Billing run assigned to Tess, and a Tester's token was refused the run. |
| 4. Claude parity, reports and product gaps | **In progress** (started 2026-12-04), in five slices: 4A Claude parity (**done 2026-12-04**, with the Automated and User story case fields), 4B global search and Connect Claude (**done 2026-12-04**), 4C overview, automation and CSV export (**done 2026-12-04**), 4D PDF run report and fewer Claude tools (**done 2026-12-04**), 4E issues and custom statuses (**done 2026-12-04**). 4F Reports section, run case paging and assignment, and extension formatting and screenshots: **done, committed 2026-12-14** (the extension's Screenshot button still needs one hand check in real Chrome). |
| 5. Go live | 5A done 2026-12-07, 5B (OAuth) done 2026-12-08, 5C (browser extension) done 2026-12-09 (hand-tested with 5B). 5D production setup built and checked locally 2026-12-09, committed 2026-12-10. Re-planned 2026-12-08: 5A ready for the internet, 5B OAuth for Claude and ChatGPT on the web, 5C browser extension, 5D production setup (one container), 5E automatic tests and releases, 5F first deployment. |

**How Phase 0 differs from the steps below:**
- It runs locally in Docker, because there is no Azure account yet: Postgres, Azurite (blob storage) and Mailpit (email). Redis was used for sessions until 2026-12-07, when it was removed. Moving to Azure means changing `.env` values only; see README.
- Deferred to the phase that first needs them:
  - The background worker: added in slice 2A as a Postgres-backed job queue (a `jobs` table and one `worker` container; no Service Bus). It runs large CSV imports, sends all emails (invites and notifications, since 2C) and removes purged attachment files.
  - `cli/`: dropped for now (no integrations, 2026-12-04).
  - `infra/` Bicep and CI/CD: when an Azure account exists.

**Carried into Phase 1 (small Phase 0 follow-ups):**
1. Roles page: change it to the master–detail layout (role list beside the permission grid, Reset and Save), keep View always on, and decide whether to seed a third Manager role.
2. Pending invites: allow adding or changing projects on an invite before it's accepted. Today the only way is to revoke it and invite again.

### Phase 0: Foundations (weeks 1–2)
1. Pick the product name and set up the design system: tokens, table, form, drawer and modal components.
2. Create a monorepo with `api/` (FastAPI), `web/` (React), `cli/` (Node), and `infra/` (Bicep).
3. Stand up Postgres, Blob storage and Container Apps (API, worker, web) for dev and staging, with CI/CD.
4. Build tenancy: organisations, users, invite flow, email + password login, sessions, the RLS policy on `org_id`.
5. Build the permission engine: roles, `project_members`, a `require("test_case.edit", project_id)` dependency used on every route.
6. Set up the activity log writer, soft delete with `deleted_at`, the key counter service and the attachment upload flow.

**Gate A:** a user can sign up, create a project, invite a teammate with a role, and every route enforces that role.

### Phase 1: Core MVP (weeks 3–8)
1. Build the repository: suites, sections, drag-to-reorder, and a three-pane UI (tree, case list, case detail).
2. Build the case editor: rich text (TipTap), steps grid, image paste, estimate, priority, type. Every save writes a `test_case_versions` row.
3. Seed the five result statuses with the final flag, and add admin rename and reorder.
4. Build test runs: all, filter and manual selection; filter as a snapshot; assignment and bulk assign; deadline.
5. Build the execution screen: case list with status filter, result form, bulk add result, attachments, "assigned to me".
6. Build the run dashboard: status bar, % complete from final statuses, burndown (ideal vs remaining), workload per tester.
7. Add run locking and the delete-to-recycle-bin flow.
8. Build the My Work page.
9. Write tests for every rule in the Tricky behaviours checklist.
10. Basic CSV import of test cases (column mapping, one-row-per-step layout, all-or-nothing), so the pilot team can bring in their spreadsheets. Moved from Phase 2 on 2026-12-03.
11. Onboarding: three optional sign-up questions (current tool, automation framework, issue tracker) that drive a getting-started checklist.

**Gate B (internal pilot):** our own QA team runs a real regression cycle in the product instead of spreadsheets.

### Phase 2: Depth (weeks 9–14)
1. Custom fields (all 10 types) for cases and results, with project scoping, required fields and reorder. (Issues get no custom fields in Phase 2: decided 2026-12-03.)
2. Field sets and test case types.
3. CSV export, and the full import wizard: saved mappings, custom-field columns, import in the worker. Basic import ships in Phase 1.
4. Test plans: create with up to 50 runs, the "ungrouped only" filter, overview stats, duplicate.
5. Issue tracker, **slim** (decided 2026-12-03, because Azure DevOps stays the team's real tracker): key, title, description, status, priority, assignee, reporter, due date; list with filters and side panel; status transitions with resolution comments; history tab. No custom fields, bulk delete or time tracking on issues yet.
6. Issues from results: "Add Issue" on a failed or blocked result, plus an org setting to auto-create on Failed (**off** by default).
7. Requirements: CRUD, tags, External ID, case linking, derived status, trend indicator. A **References** field on test cases (comma-separated requirement or ticket IDs) links them from the case form.
8. Comments with @mentions, in-app and email notifications, the project activity stream.
9. Version history view and diff for cases. Recycle bin restore. Audit log viewer.
10. Dashboards (slice 2D, added 2026-12-03 after reviewing Tuskr's screens): a project Dashboard that replaces Overview (tiles for cases, runs and % complete; progress per status over time; status breakdown; work distribution; planned vs actual time; an execution matrix over recent runs; failure rate per suite; activity). The run dashboard gains status tiles that filter the case list, a Details tab, a status breakdown, failure rate per suite and run activity. The run page gets a section filter. Gating (decided 2026-12-04): the project Dashboard needs Dashboard › View; without it the same page shows a simple overview (my open work in this project, members, activity). The run dashboard stays open to anyone who can see the run, and other people's time stays hidden without Dashboard › View. The execution matrix shows the last 10 runs and at most 200 cases, failing cases first, with a suite filter and a failing-only toggle. Charts use one axis each and every chart has a table view. Email, Export and Share of dashboards wait for Phase 4 reports.

**Gate C (internal, decided 2026-12-03):** a second internal team, or a second project, runs a full cycle using custom fields, a plan, issues from results, requirements and comments. External beta waits until TestHub is offered outside the team.

**Re-planned 2026-12-04:** no tool integrations for now (Azure DevOps, Playwright and JUnit import, the CLI, Teams and Slack, webhooks), and no AI assistant (including AI Analyze on requirements). Instead, TestHub connects to Claude through an MCP server. The earlier Phase 3 and 4 lists are replaced by the three phases below.

### Phase 3: API tokens and MCP (about 1–2 weeks)
1. **3A API tokens:** personal tokens in Profile (read-only or read-write, expiry, revoke, last used), accepted as `Authorization: Bearer` on the API; API docs pages; rate limits (in Redis at first; in Postgres since 2026-12-07).
2. **3B MCP server:** a streamable-HTTP `/api/mcp` endpoint on the API, using the official Python MCP SDK. Tools call the same code and permission checks as the web app, so Claude can do only what the token's owner can do, and its changes are audited under that person. Read tools (projects, cases, runs, results, issues, requirements, dashboard numbers) and write tools (create or update cases, create runs, assign, add results, create issues, comment); no delete tools. Setup steps for Claude Code.

**Gate D:** from Claude Code, ask what failed in a project's last run and create and assign a run; answers match the web app, and a Tester's token is refused writes its role doesn't allow.

### Phase 4: Claude parity, reports and product gaps (about 4–5 weeks; re-planned 2026-12-04)
1. **4A Claude can do what the app does** (decided 2026-12-04): MCP tools for every action a person can take in the app, within their permissions: suites and sections, full case fields, run edits, lock, selection and bulk results, plans, issue updates and status changes, requirements, comments, and for admins projects, members and invitations. Deletes go to the recycle bin only (tools marked destructive, so Claude Code asks first), with a restore tool. Left out on purpose: sign-in, passwords and tokens, CSV import and file upload, drag-and-drop reordering, notification settings, and org configuration (custom fields, field sets, case types, roles, statuses, settings). No "Copy suite" feature. **Done 2026-12-04:**
   - 68 MCP tools: 25 read, 35 write and 8 delete.
   - A test fails when a new API write action has neither a tool nor a reason for leaving it out.
   - Checked in real Claude Code: it created a suite and section and copied a case into it, and the web app matched.
   - Also added the same day, at the user's request: built-in **Automated** (Yes/No) and **User story** (ticket ID or link) fields on test cases. They are not versioned, can be filtered and bulk-edited, are included in CSV import and export, and Claude can read and set them (migration 0008).
2. **4B Global search and Connect Claude** (scope cut 2026-12-04: help boxes and the sidebar/phone layout moved to future scope). **Done 2026-12-04:**
   - **Ctrl K search** across every project you can see. Each kind of item is searched only where your role can see it, and exact keys come first. Claude has it too, as the MCP `search` tool.
   - **Profile › API tokens › Connect Claude** makes a token and shows the exact `claude mcp add` command.
   - **Team `.mcp.json`:** the same page gives a file to commit, using `${TESTHUB_TOKEN}` from each person's environment. The expansion was checked with Claude Code 2.1.
3. **4C Overview, automation and CSV export** (done 2026-12-04; cut down on 2026-12-04 because the dashboards already cover most report needs):
   - an **Overview** page comparing every project the person can see a dashboard for (cases, % automated, active and overdue runs, results, % passed, failed, open issues), plus each person's results and remaining work across them;
   - an **Automation by suite** card and a **Test cases and coverage** card (priority, type, requirements without test cases) on the project dashboard;
   - **CSV download** on every project and run dashboard card and on the Overview tables;
   - a **Flaky** badge and filter in the execution matrix (passed and failed within the shown runs), and an **Only without test cases** filter on Requirements;
   - MCP: `compare_projects` and `flaky_tests` (71 tools at the time; merged to 59 in 4D); `project_summary` adds automation and coverage; `list_requirements` gains `uncovered_only`.
4. **4D PDF run status report and fewer Claude tools.** **Done 2026-12-04:**
   - A **PDF** button on every run, for everyone who can view the run. The worker builds the PDF with WeasyPrint (no browser) and it downloads when ready.
   - **The report** is an A4 PDF with page numbers. It contains:
     - the summary tiles (cases, % complete, % passed, remaining, deadline, locked);
     - the status bar and counts;
     - details;
     - a burndown chart (left out for runs under 2 days old);
     - breakdown by section and failure rate by suite;
     - workload;
     - failed and blocked cases, each with its latest comment, author and linked issues;
     - every case in the run.
   - **Same rules as the screen:** other people's time needs Dashboard › View, and need-to-know roles get only their own cases.
   - **File lifetime:** files are kept 1 day (7 until 2026-12-07), then the worker deletes them and the download says the PDF has expired.
   - **Claude tools merged from 71 to 59** (25 read, 32 write, 2 delete), because the user found 71 too many:
     - `get` takes any key;
     - `delete` moves several items of mixed kinds to the recycle bin in one call;
     - `lock_run` also unlocks;
     - `link_issue` also unlinks;
     - `add_results` handles one case or many.
   - Checked in real Claude Code: it read a case and an issue, recorded results, locked and unlocked a run, and deleted two issues and a run in one call, then restored them.
5. **4E Issues and statuses.** **Done 2026-12-04:**
   - **Issues** get an estimate and time spent (migration 0009, in the issue history and an Estimate / spent column).
   - **Issue files:** up to 5 per issue, which can also be added while creating it. They are kept when the issue is deleted and removed on purge.
   - **Issue bulk delete:** checkboxes and a bulk bar. Each issue is logged, so the recycle bin shows who deleted it.
   - **Custom result statuses:** up to 5 more (10 in total), from Admin › Statuses.
     - Final custom statuses count as complete. A custom status never counts as passed or failed, and requirements treat it as in progress.
     - Custom statuses can be deactivated (hidden from pickers; old results keep showing them) and reactivated. The 5 built-in ones keep their meaning.
   - **Notifications (decided 2026-12-04):** polling stays, and server-sent events are not needed at this size.
     - The bell now polls a tiny `GET /me/notifications/summary` (unread count, newest time) every 30 s, and only while the tab is visible.
     - It fetches the list only when that summary changes.
     - Revisit live updates only if a feature needs them, such as several testers watching one run at once.
   - **Filter audit (2026-12-04):** fixed literal `%`/`_` in searches, HTML tags matching description searches, other projects' key prefixes matching, admins missing from people filters (new `GET /projects/{id}/people`), bulk actions missing from the audit log's area filter, the case search box not following the URL, and Requirements › Uncovered not surviving a reload.
     - Known gaps, not fixed yet: many filters are not kept in the URL (case priority/type/automated/custom fields, issue filters and sort, run search, dashboard ranges, matrix toggles, Overview sort); activity and audit date filters use the browser's time zone; the issue list stops at 500 and the case list at 200 with no paging; the matrix has no control for how many runs it shows.

**Future scope** (decided 2026-12-04, not planned now):
- a calendar of run deadlines with an iCal feed;
- integrations with Azure DevOps, Playwright/JUnit/CLI result import, Teams/Slack and webhooks;
- dismissible help boxes on every page;
- a collapsible sidebar and phone layout, including the cramped case table when the detail pane is open;
- a report builder with saved reports (bar, line, table; fixed dimensions and metrics), only if the QA team asks for it at Gate E.

**Gate E:** the QA team uses the overview, CSV exports, the PDF and search in a real cycle.

### Phase 5: Go live (about 3–4 weeks; needs an Azure subscription and the owner's OK)

**Decided 2026-12-07:** TestHub is used internally only, but it is **public on the internet, protected by sign-in** (option C). People reach it from the office, from home and from phones without a VPN, and Claude Desktop and claude.ai connectors can work. The other options were an office-IP allowlist (A) and VPN-only (B). Because the sign-in page is public, the app is hardened first (5A). Email goes through **SendGrid** (decided 2026-12-07).

**5A Ready for the internet: done 2026-12-07** (built and tested locally; 14 new API tests, browser check 31/31):
1. **Two fixed organisations, locally and when deployed, each with a built-in admin** (a shared login, not a mailbox): **cloudlex** with admin@cloudlex.com for the QA team, and **cloudlex-dev** with devadmin@cloudlex.com for developers. When the API starts it creates whatever is missing (under a Postgres advisory lock), using `ORG_ADMIN_PASSWORD` / `DEV_ORG_ADMIN_PASSWORD` from `.env` (Key Vault when deployed). The first sign-in forces a password change. Nobody can demote, deactivate or send a reset link to a built-in admin, and Forgot password never emails it. If its password is lost, the only recovery is `python -m app.admin_cli reset-builtin-password [--email …]` on the server. **Public sign-up is off** (`ALLOW_SIGNUP`, on only in tests). An email belongs to one organisation; developers who need both use `name+dev@cloudlex.com`. Locally, the old "cloudlex" org became cloudlex-dev (MM and IM kept), and the 44 other test orgs were deleted.
2. **Sign-in attempt limits:** 10 wrong passwords lock an account for 15 minutes (audited, the person is emailed, an admin can **Unlock**). 30 failures per IP per 15 minutes, counting unknown emails. The IP comes from the connection; 5B must turn on uvicorn `--proxy-headers` behind Azure's ingress.
3. **Password rules:** at least 10 characters, not one of 9,159 common passwords (bundled from SecLists and the NCSC list, no outside call), and not containing the email name. Existing passwords keep working.
4. **Forgot password:** always the same reply; a one-time link valid 1 hour, at most 3 per hour; it ends every other session. Admins can **Send reset link** (24 hours), and never see the link.
5. **Security headers** on every API response (nosniff, no framing, referrer and permissions policies, a strict CSP except `/api/docs`, HSTS when cookies are secure). Outside `local`, the API refuses to start if cookies aren't secure, sign-up is on, or `WEB_URL` isn't https. The web app's own CSP goes in the 5B web server config.
6. **Admin controls for API tokens:** Admin › API tokens lists everyone's tokens, with revoke. Admin › Settings can turn tokens off, turn Claude (MCP) off, allow read-only tokens only, and set a maximum lifetime of 30, 90 or 365 days. Tokens of deactivated people no longer work. Nothing logs passwords, cookies or the Authorization header.

**Decided 2026-12-08:** about 20 people use TestHub, so production is **one container** (web, API and worker together), a PostgreSQL **B1ms** server (about $15 a month) and **no staging**. The company uses **Claude Team/Enterprise and ChatGPT Business/Enterprise**. Their workspace connectors need OAuth so that each person acts as themselves, so OAuth moved ahead of the production setup. The slices were re-planned: 5B OAuth, 5C browser extension, 5D production setup, 5E automatic tests and releases, 5F first deployment. **Changed 2026-12-09 (user):** at most 1 replica, and it scales to zero when idle (see 5D).

**5B OAuth for Claude and ChatGPT on the web: done 2026-12-08** (built and tested locally; 13 new API tests, browser check 26/26):
1. **TestHub is its own OAuth 2.1 server**, built on the MCP library's `mcp.server.auth`:
   - discovery: `/.well-known/oauth-authorization-server` and `/.well-known/oauth-protected-resource/api/mcp`; a 401 from `/api/mcp` points there;
   - endpoints: `/register` (dynamic registration), `/authorize`, `/token`, `/revoke`;
   - PKCE S256 is required; public clients are allowed;
   - every secret, code and refresh token is stored hashed.
2. **Redirect allow-list** `OAUTH_REDIRECT_HOSTS`: claude.ai, claude.com, chatgpt.com, plus loopback (Claude Code). A phishing site can't register itself. The app's name on the consent page comes from the verified redirect host, never only from the name the client gave.
3. **Consent page** `/oauth/consent/:id`:
   - it sits behind the normal sign-in, including the forced password change, and returns there afterwards;
   - it shows who, which organisation, and **Read only** (the default) or **Read and write**;
   - Allow or Deny, plus "Not you?";
   - answered, expired and unknown requests are explained, and so are organisations with tokens or Claude turned off.
4. **Tokens:**
   - the access token is an ordinary `thp_` API token linked to the connection, valid 1 hour, so every 5A rule applies (scope, rate limit, deactivated people, tokens off, Claude off, read-only);
   - the refresh token (`thr_`) changes on every use, and reusing an old one ends the connection;
   - the organisation's longest token lifetime caps a connection.
5. **Connected apps** in Profile and in Admin › API tokens, with **Disconnect**, which stops its tokens at once and is audited (`oauth.connected` / `oauth.disconnected`). OAuth tokens don't appear in the token lists.
6. **Limits and clean-up:** `/register` allows 20 an hour per address and `/token` 600. The worker removes old requests, ended tokens, and clients unused for 30 days.
7. **For 5D:** the container must serve `/.well-known/*`, `/authorize`, `/token`, `/register` and `/revoke` before the web app's fallback route. ChatGPT's exact callback host is checked at the first deployment.
8. **Before connecting claude.ai or ChatGPT:** the company should confirm that sending test data to Anthropic and OpenAI is allowed.

**5C Browser extension for Chrome and Edge** (built 2026-12-08, hand-tested and done 2026-12-09; 7 new API tests, 414 in all; browser checks 27/27 and 7/7 for the update notice):
1. A **side panel** next to the app under test. The person picks a project and then a current run (or **creates a run** from suites, sections or cases), browses its suites and sections, selects cases and sets a **status** with a comment.
2. **Evidence:** the tester takes screenshots however they like and **pastes** them (Ctrl+V) or **attaches** files. Saving creates one result per selected case, each with the files attached. (The Tab and Screen capture buttons were built, then dropped on 2026-12-08 at the user's request. That also removed the `activeTab` and `<all_urls>` permissions.)
3. **Sign-in** with the 5B OAuth:
   - the extension's fixed ID is trusted through `EXTENSION_IDS`, which covers its `chrome-extension://` origin and its `chromiumapp.org` redirect, for that exact ID only;
   - its connections are governed by a new "Browser extension" organisation setting, not by the Claude switch.
4. **API changes:** bulk results return the result ids, and run cases include suite and section ids.
5. **Works like the web run page** (changed 2026-12-08 at the user's request): clicking a case opens it with **Add result** (status, comment, time taken, pasted or attached screenshots), then the steps and earlier results; ticking cases offers **Set result** for all of them. **@mentions in result comments** (web and extension) notify by bell and email with a link to the result.
6. **Assign to…** (added 2026-12-08): people whose role can edit runs can assign the selected cases to someone, or to nobody, using the existing `POST /runs/{id}/assign`. Each case shows its assignee.
7. **Install:** a zip downloaded from TestHub ("Load unpacked"). The Chrome Web Store (unlisted) or Edge Add-ons can come later.
   - **Update notice** (added 2026-12-08 at the user's request: whenever the extension's code changes, people are told to download it again). An unpacked extension never updates itself. Each build gets a fingerprint of its code and address (`scripts/build-id.mjs`); `npm run zip` writes it to `version.json` beside the zip; `GET /api/v1/extension/latest` (public, reads `EXTENSION_DIR`) reports it. The panel checks on opening and hourly, and when the builds differ shows "A new version of the extension is available" with a link to Profile › Browser extension (signing in keeps the link's `#section` and `?query`). Server-only changes never need a new download.
8. **As built:**
   - the code is in `extension/` (Manifest V3, React, Vite, Tailwind), with fixed ID `lkapmgfianiihmcdmjdeilfbppihnmbk`;
   - the zip is built into `web/public/extension/` (git-ignored) and offered in Profile › Browser extension;
   - migration `0013_extension` adds `oauth_grants.kind` (`mcp` | `extension`);
   - the extension's sign-in is refused at `/api/mcp`;
   - the "Browser extension" switch is in Admin › Settings. Turning it off stops the panel with a clear message, and it works again when turned back on.
   - The browser check uses the real, unchanged build, so CORS applies as it does for a person. The dev server leaves CORS to the API (`cors: false` in `web/vite.config.ts`).
9. **For 5D:** the production image serves `/extension/testhub-extension.zip`. The release builds the zip with the production address, because the address is built in (decided 2026-12-08: testers never type it). The build takes it from `.env` or the shell: `TESTHUB_URL`, else `WEB_URL`, else localhost; so production's `WEB_URL` is enough, and a developer can point a local build at production with `TESTHUB_URL` (decided 2026-12-08). Set `EXTENSION_DIR` to the folder in the image holding the zip and `version.json` (locally `web/public/extension`, mounted read-only at `/extension`).

**5D Production setup** (planned 2026-12-09; about 1 week; files written and checked locally, nothing created in Azure without the owner's OK):

**Status: built and checked locally 2026-12-09, committed 2026-12-10. Nothing is created in Azure yet.**
- **Tests:** 430 API tests pass, ruff passes, Bicep compiles.
- **Production image on :8080** (`docker-compose.prodcheck.yml`):
  - smoke test 19/19;
  - cold start to healthy in 5–6 s;
  - stops cleanly in 2 s;
  - after waking, an email queued while asleep is sent, and a job cut off by the stop is marked failed.
- **Found by the image check and fixed:** `httpx` (used by the MCP tools) was only a test dependency, and the PDF renderer had no font cache folder.

1. **Shape:** one Container App with two containers from one image: `web` (API, OAuth, MCP, the built web app and the extension zip) and `worker`. A Container Apps Job `migrate` runs `ensure-db-role` and the migrations once per release.
2. **Scale to zero, 1 to 3 replicas** (decided 2026-12-09; corrected 2026-12-14, it is not strictly one): the app sleeps after 5 idle minutes and adds replicas, up to 3, when more than 50 requests are in flight at once. The first request after that waits for a cold start (about 10–20 s). An optional office-hours warm-up is a parameter, off by default.
   - While a job runs, the worker pings the app every 60 s so it doesn't sleep mid-job.
   - **A stuck job can't keep it awake** (the user's concern): each job kind has a time limit (email 2 min, PDF 10, purge 30, import 60). A job at its limit is failed, the pings stop, and the admins get an alert.
   - A heartbeat every 60 s (`jobs.heartbeat_at`, migration 0014) replaces the 1-hour stale rule: a running job with no heartbeat for 5 minutes is marked failed.
3. **Production image `Dockerfile.prod`:** builds the web app and the extension (with the production address), then a slim Python runtime as a non-root user; uvicorn with proxy headers, no migrations, no reload. The API serves the web app (`web_static.py`), with long caching for assets, no caching for `index.html`, and its own header policy for pages.
4. **Bicep in `infra/`:**
   - a container registry (Basic);
   - the Container App and the migrate job;
   - PostgreSQL Flexible Server B1ms on a **private network** (no public address), 7-day backups;
   - Blob Storage with **account keys turned off** (the app signs links with a user delegation key through its managed identity);
   - Key Vault for every secret, read through one managed identity;
   - Log Analytics (capped) and email alerts.

   The region is a parameter.
5. **Email:** SendGrid through the other project's existing account (no extra cost), with a TestHub-only Mail Send key in Key Vault.
6. **Custom domain** (for example `testhub.cloudlex.com`) with a free managed certificate.
7. **Optional, decided later:** a web application firewall (Azure Front Door, about $35+ a month).
8. **Rough cost:** about $30–50 a month (the database is most of it; the app costs little while it sleeps).

**5E Automatic tests and releases in Azure DevOps** (2–3 days; changed 2026-12-09: the code moves from GitHub to Azure DevOps before deployment):
1. Move the repository, with its history, to Azure Repos.
2. An Azure Pipelines build runs the API tests and the web type-check and builds on every push and pull request.
3. A release pipeline builds the image (`az acr build`), runs the migrate job, then deploys a new revision, after a manual approval on an Azure DevOps environment. It signs in to Azure through a service connection with workload identity federation (no stored secret). A bad release is rolled back by switching to the previous revision.

**5F First deployment and go-live checks** (about 1 week):
1. Deploy; the fixed organisations and admins are created at start-up; invite the team.
2. A backup restore drill, a load test (100k cases, 1M results), and a security review that includes trying to break the sign-in and OAuth.
3. Alerts for downtime and errors, sent to the admins.
4. Claude Code: only the URL changes, in Connect Claude and the team `.mcp.json`.
5. Add the TestHub connector in Claude and ChatGPT workspace settings, then check that a person connects, records a result, and disconnects.

**Later, only if wanted:** Microsoft sign-in (company accounts) or two-step verification; a staging environment.

**Gate F:** TestHub runs on Azure behind its own domain, the team signs in and gets real email, backups restore, the claude.ai and ChatGPT connectors work as each person, and the browser extension records results with screenshots.

**Later, only if needed:** client portal, timesheets, multilingual UI, Microsoft SSO, billing, import from TestRail or Tuskr, and the dropped integrations.

---

## 9. Testing, risks and open decisions

### Testing approach
- **Permission matrix tests:** for every route, every seeded role gets an allowed or denied assertion. This is generated, not hand-written.
- **Behaviour tests** for each item in the Tricky behaviours checklist.
- **API contract tests** from the OpenAPI spec, so the CLI and AI tools never drift from the API.
- **End-to-end tests** in Playwright for create case → create run → add result → dashboard updates. The results go into our own product, so we use what we build.
- **Load test** at 100k cases and 1M results per org before GA.

### Risks

| Risk | Impact | Mitigation |
|---|---|---|
| Scope creep from 14 modules | GA slips | Hold each gate; Phase 4 items can move after GA |
| Slow run dashboards on large runs | Poor UX at scale | Keep `current_status_id` denormalised on run_cases; precompute burndown points nightly and on write |
| Report builder becomes a query engine | Months of work | Fixed dimensions and metrics per entity, not free-form SQL |
| Webhook storms from bulk results | Receiver overload, our queue backlog | Batch events per run within a 5-second window |
| AI acting outside a user's rights | Data leak or unwanted edits | Tools call the API with the user's token; bulk edits need a confirm step |
| Brand or copy too close to Tuskr | Legal exposure | Own name, own design system, our own help-centre text |

### Open decisions
- Product name and whether it is internal-only or sold.
- ~~Should a Failed result auto-create an issue by default, or only when a setting is on?~~ Decided 2026-12-03: an org setting, off by default.
- ~~Native Jira integration in Phase 3, or webhook recipe only?~~ Decided 2026-12-03: Azure DevOps is native (our team's tracker); Jira is a webhook recipe. Superseded 2026-12-04: no integrations for now; Claude connects through MCP.
- Single shared database with RLS, or a database per large tenant?
- Pricing model: free tier limits and per-seat price.

---

## Sources

All Tuskr behaviour above comes from Tuskr's public site and knowledge base, read on 3 December 2026:
[Features](https://tuskr.app/features) ·
[Knowledge base index](https://tuskr.app/kb) ·
[Test cases](https://tuskr.app/kb/latest/test-cases) ·
[Test runs](https://tuskr.app/kb/latest/test-runs) ·
[Test plans](https://tuskr.app/kb/latest/test-plans) ·
[Issue tracking](https://tuskr.app/kb/latest/issue-tracking) ·
[Requirements](https://tuskr.app/kb/latest/requirements) ·
[Reports](https://tuskr.app/kb/latest/reports) ·
[Roles and privileges](https://tuskr.app/kb/latest/admin/concepts/roles) ·
[Administration](https://tuskr.app/kb/latest/admin) ·
[Custom fields](https://tuskr.app/kb/latest/admin/concepts/custom-fields) ·
[Field sets](https://tuskr.app/kb/latest/admin/concepts/field-sets) ·
[Result statuses](https://tuskr.app/kb/latest/admin/concepts/result-statuses) ·
[Webhooks](https://tuskr.app/kb/latest/admin/concepts/webhooks) ·
[Integrations](https://tuskr.app/kb/latest/integrations) ·
[AI assistant](https://tuskr.app/kb/latest/ai)
