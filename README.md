# TestHub

Test case management: projects, test cases, test runs and reporting. The build follows [PLAN.md](PLAN.md). This repo is at **Phase 0 (Foundations)**: tenancy, auth, invites, roles and permissions, projects, the activity log, attachments, and the web app shell.

Everything runs locally in Docker. Where the plan calls for Azure services, a local stand-in is used, so moving to Azure later means changing `.env` values, not code.

| Azure service (from the plan) | Local stand-in |
|---|---|
| Azure Database for PostgreSQL | `postgres:16` container |
| Blob Storage | Azurite (Microsoft's storage emulator) |
| SendGrid email | Mailpit (catches every email, has a web inbox) |

## Start

You need Docker Desktop and nothing else.

```bash
docker compose up --build
```

The first build takes a few minutes. Database migrations run each time the API starts.

| What | URL |
|---|---|
| Web app | http://localhost:5173 |
| API docs (Swagger) | http://localhost:8000/docs |
| Health check | http://localhost:8000/health |
| Mailpit inbox (invite emails) | http://localhost:8025 |

The API, worker and web containers mount the source folders and reload when files change. The **worker** runs background jobs (large CSV imports) from a `jobs` table in Postgres; it needs no extra service. Admins can follow jobs in **Admin › Jobs**.

Stop with `docker compose down`. Add `-v` to also delete the database, uploaded files and `node_modules` volumes.

### First sign-in

There is no public sign-up. TestHub has two fixed organisations, each with a **built-in admin**: a shared login, not a real mailbox.

| Organisation | Built-in admin | For |
|---|---|---|
| **cloudlex** | admin@cloudlex.com | the QA team |
| **cloudlex-dev** | devadmin@cloudlex.com | developers to test in |

1. In `.env`, set `ORG_ADMIN_PASSWORD` and `DEV_ORG_ADMIN_PASSWORD` (see [.env.example](.env.example)). When the API starts it creates any organisation or built-in admin that is missing. An organisation with no password set is skipped, with a message in the API log.
2. Sign in with that password. TestHub asks for a new one before anything else.
3. Invite real people from **Admin › Users**. They set their own password from the invitation email.

A person's email belongs to one organisation only. A developer who also needs the QA organisation uses a second address, such as `name+dev@cloudlex.com` (Microsoft 365 delivers plus-addresses to the same inbox).

Nobody can demote, deactivate or send a reset link to a built-in admin, and **Forgot password** never emails them.

### Lost the built-in admin password

Run this on the server. It prints a new temporary password once; it must be changed at the next sign-in, and every existing sign-in of that account ends.

```bash
docker compose exec api python -m app.admin_cli reset-builtin-password
docker compose exec api python -m app.admin_cli reset-builtin-password --email devadmin@cloudlex.com
```

On Azure, 5D runs the same command in the API container.

## Configuration

Every setting has a working default in [docker-compose.yml](docker-compose.yml). To override one, copy [.env.example](.env.example) to `.env` and edit it. `.env` is git-ignored.

The product name is set in one place on each side: `APP_NAME` in [api/app/config.py](api/app/config.py) and [web/src/config.ts](web/src/config.ts).

## Tests

```bash
docker compose run --rm api pytest
```

The tests run against a separate `testhub_test` database, so they never touch your dev data. Mailpit must be running, because the invite test reads the email from its API. The suite covers:

- **Auth:** log in, log out, deactivated users, password change. Each test makes its own organisation through sign-up, which the tests turn on (`ALLOW_SIGNUP=true` in `conftest.py`); it is off everywhere else.
- **Hardening (5A):** the fixed organisations, sign-in lockout and the per-IP limit, password rules, forgot and reset, admin reset links, security headers, the production start-up check and the admin token controls.
- **Tenant isolation:** checked through the API and also with direct SQL as the restricted database role.
- **Permission matrix:** every project route × admin / Lead / Tester / non-member.
- **Invites:** the full flow, including the email arriving in Mailpit.
- **Key counter:** parallel project creates get gap-free numbers.
- **Soft delete.**
- **Attachments:** a real upload to Azurite and download back.
- **CSRF:** the Origin check.
- **Custom fields:** validation for all 10 types, required fields, project scope, field sets, result fields, admin-managed case types.
- **Import and export:** custom-field and ID columns, saved mappings, an export/import round trip, and large imports run by the worker (`run_pending_jobs()` runs jobs inside the test).

Web type-check and production build:

```bash
docker compose exec web npx tsc --noEmit
docker compose exec web npx vite build
```

## How it works (short version)

- **Multi-tenancy:** every tenant table has `org_id`, protected by Postgres row-level security.
  - The API's normal connection uses the `testhub_app` role, which has no superuser or BYPASSRLS rights, and sets `app.org_id` for each transaction.
  - The owner connection is used only where the org isn't known yet: sign-up, login and invite acceptance.
- **Sessions:** a random ID whose SHA-256 hash is stored in the Postgres `sessions` table (no Redis since 2026-12-07), with a 14-day sliding expiry (pushed forward at most once a minute; the worker deletes expired rows hourly), sent as an HttpOnly, SameSite=Lax cookie. Requests that change data must send an `Origin` that is in `CORS_ORIGINS`.
- **Permissions:** roles hold `area.action` strings such as `test_case.edit`, and a user has one role per project. Org admins pass every check. Non-members get 404 and members without the permission get 403. The web app hides what you can't do, and the API enforces it either way.
- **Seeded roles:** each new org gets **Tester** (view projects, test cases and test runs) and **Lead** (view and edit everything). Admins can edit both or add new ones under Admin › Roles.

## Gate A: manual check

1. Sign in at http://localhost:5173 as devadmin@cloudlex.com (see [First sign-in](#first-sign-in)).
2. Choose **Create › Project**, enter a name (a key such as `MM` is suggested), and create it.
3. Go to **Admin › Users › Invite user**, enter an email, add the project with the **Tester** role, and send.
4. Open http://localhost:8025, open the invite email, and copy the link into a **private window**. Set a name and password.
5. As the Tester, check that:
   - only that project is visible;
   - there is no Create menu, no Admin section, and no project settings button;
   - calling the edit API directly is refused. In the browser console, run:
     ```js
     fetch("/api/v1/projects/<project id from the URL>", {method: "PATCH", headers: {"Content-Type": "application/json"}, body: '{"name":"x"}'}).then(r => r.status)
     ```
     It returns `403`.
6. Back in the admin window, open the project. The activity list shows the project being created, the invite being sent, and the Tester joining.

## Phase 1: manual check (Gate B rehearsal)

Use two browser windows: your admin, and a private window for a Tester.

1. Sign in as a built-in admin whose organisation is new (the welcome steps appear once per organisation). The **Tell us about your team** step appears: pick *Spreadsheets*, *Playwright* and *Azure DevOps*, then **Continue**. On Projects, the **Getting started** card lists six items; *Connect Playwright* and *Connect Azure DevOps* say *Coming soon*.
2. Use **New project** on the card. Open **Test Cases › Import CSV** and import a spreadsheet saved as CSV, one row per step: rows with an empty title continue the case above. Missing suites and sections are created.
3. Add a case by hand with **New test case**: two steps, and paste or upload an image into a step.
4. **Admin › Users › Invite user** with no projects. In *Pending invitations* choose **Edit**, add the project as **Tester**, and save. Accept the email from http://localhost:8025 in the private window.
5. **Test Runs › New test run**: choose **By filter**, tick a suite (the count updates), and assign every case to the Tester.
6. As the Tester, open **My Work**: the run shows `0 / N` and the testing queue lists the cases. Open a case, record **Passed** with a time spent, and another as **Failed**. Back in My Work, tick a case, choose **Blocked** and **Record result**; the queue gets shorter.
7. As the admin, open the run's **Dashboard** tab. Check that % complete, the burndown (today's dot and the dashed ideal line to the deadline; **Show as table** lists each day) and the workload row for the Tester (cases, done %, estimate, time spent) match what you entered.
8. Edit one of those cases and save. The run's Cases tab shows `runs v1 (case is now v2)`.
9. **Lock** the run. The Tester can no longer add results, and the run leaves their My Work.
10. The **Getting started** card now shows 4 of 6 done. In **Admin › Roles**, pick a role: ticking *Add & edit* or *Delete* also ticks *View* and locks it; **Reset** undoes unsaved changes.

## Phase 2A: manual check (fields and data)

1. **Admin › Custom fields**: add a required **Dropdown** "Component" with choices Web, API, Mobile, and a plain text field "Endpoint". On the **Results** tab, add a required text field "Build". Use the arrows to reorder.
2. **Admin › Field sets**: add a set "API" containing Endpoint. **Admin › Case types**: add, rename and reorder a type; deleting a type that cases use asks where to move them.
3. Edit a test case: **Additional fields** shows Component (Save stays disabled until it's filled). Pick the **API** field set and Endpoint appears. After saving, the detail pane shows the values and the field set.
4. On Test Cases, filter by **Component: Web**, then **Export CSV**: the file has the filtered cases with a Component column.
5. **Import CSV** with a Component column: it's matched automatically. A value that isn't a choice is reported by row and nothing is imported. **Save this mapping**, then pick it under **Use a saved mapping** for the next file.
6. Import a file over 5,000 rows: it runs in the background with a progress bar, and **Admin › Jobs** lists it.
7. In a run, **Add result** waits for Build; the result history shows it. Bulk results skip required result fields (the bar says which).

## Phase 2B: manual check (plans, issues, requirements)

1. **Test Plans** (sidebar, under Test Runs): create a plan "Release 2.4". **Add runs** picks existing runs ("Only runs not in a plan" is on by default); **New run in plan** opens the run wizard with the plan chosen. The tiles show runs, cases, % complete, % passed and overdue runs. A plan holds up to 50 runs.
2. **⋯ › Duplicate for the next cycle**: a copy of the plan with fresh runs. Each run's selection is applied again to today's cases, people keep their cases, and everything starts Untested.
3. In a run, record **Failed** on a case: the result shows **Add issue** (prefilled title, the comment as description) and **Link existing**. The new issue's key (MM-I1) appears on the result.
4. **Issues**: filter by status, priority, assignee, reporter; sort by key, title, priority or due date. The side panel has **Change status** (with an optional comment) and a **History** tab. Testers can report and edit issues, not delete them.
5. **Admin › Settings › Create an issue for every Failed result** (off by default): each failure, single or bulk, then gets its own issue.
6. **Requirements**: add one with an External ID and tags, then **Link test cases**. Its status follows the cases' latest results: Failed if any failed, Blocked if any blocked, Passed when all passed. A case can also link itself: put the requirement's key or External ID in **Advanced › References** on the case form.

## Phase 2C: manual check (comments, notifications, recycle bin, audit log)

Use two browsers: an admin, and a Tester on the same project.

1. **Comments**: open a test case › **Comments**, type `@` and pick the Tester from the list (or type their full name and a space), then **Comment** (or Ctrl+Enter). A tagged person shows as a highlighted name; plain text isn't a tag. Runs (a **Comments** tab), issues (a **Comments** tab) and requirements (at the bottom of the panel) have the same thread. Replies go one level deep. Only the author edits; the author or an admin deletes.
2. As the Tester: the **bell** in the top bar shows 1, and **My Work** shows **Unread messages**. The email is in Mailpit (http://localhost:8025), sent by the worker. Clicking the notification opens the case and marks it read; **Mark all read** clears the rest. The bell refreshes every 30 seconds.
3. **Assignments**: creating a run assigned to someone, assigning cases in a run, and assigning an issue each send one notification. **Profile › Email notifications** turns the emails off per kind; the bell still shows them.
4. **Version compare**: a case's **History** tab, tick two versions, **Compare**. Only changed fields are shown, with words removed and added marked.
5. **Admin › Recycle bin**: delete a section, then **Restore** it; its cases come back. A case or section can't come back while its parent is still deleted (it says which to restore first). An External ID taken in the meantime is refused. **Delete for good** is refused for test cases used in a run: the run keeps them.
6. **Admin › Audit log**: filter by person, action, project and dates; **Load more**; **Export CSV**.
7. **Dashboard › Activity**: filter by person, kind of item and dates.

## Phase 2D: manual check (dashboards)

Use an admin and a Tester on the same project, with a couple of runs that have results (one Failed).

1. **Dashboard** (the project's first sidebar item, formerly Overview): tiles for test cases, active runs (not locked), % complete, results and % passed in the range, open issues. Switch **7 / 30 / 90 days**; the result numbers change.
2. Charts: results per day by status, status of active runs, failure rate by suite, work distribution, planned vs actual time. Hover for exact numbers; **Show as table** on each shows the same data as a table.
3. **Execution matrix**: each case's current status in the last 10 runs, cases with a failure first. Filter by suite, or tick **Only cases with a failure**. A dashed cell means the case isn't in that run. At most 200 cases are shown; filter by suite to see the rest.
4. As the Tester (no Dashboard › View): the same page shows **My open work here** (runs with your unfinished cases, opening with *Assigned to me*, and issues assigned to you), the members and the activity.
5. A run's **Dashboard** tab: click a status tile (for example **Failed**) to open the Cases tab filtered to it. Also: breakdown by section, failure rate by suite, recent results. The run dashboard stays open to anyone who can see the run; other people's time stays hidden without Dashboard › View.
6. A run's **Details** tab: description, test plan (a link), how cases were chosen, who created it, lock state.
7. The run's Cases tab has a **Section** filter (grouped by suite). Status, assignee, section and *Assigned to me* filters are in the URL, so a filtered list can be shared as a link.

## Phase 3A: manual check (API tokens)

1. **Profile › API tokens › New token**: name it, pick *Read only* or *Read and write* and an expiry (30, 90 or 365 days). The token is shown once; **Copy** it. The list shows the name, the first characters, access, last used and expiry, never the token itself.
2. Use it: `curl -H "Authorization: Bearer <token>" http://localhost:5173/api/v1/me`. A read-only token gets 403 on anything that changes data. It can do only what your role allows.
3. **Revoke** stops it straight away (401). Deactivating a person stops all their tokens.
4. API docs: http://localhost:5173/api/docs. Click **Authorize**, paste a token, then *Try it out* on any call.
5. **Admin › Audit log** shows tokens created and revoked. Tokens can't create or revoke tokens or change the password; that needs a signed-in browser. Each token may make 600 requests a minute (then 429).

## Connect Claude (MCP)

TestHub has an MCP server at `/api/mcp`, so Claude Code can read and change TestHub for you. Claude acts as you: it can do only what your role allows, and everything it changes appears in the audit log under your name.

1. In TestHub, open **Profile › API tokens › Connect Claude**. It makes a token called "Claude Code" with read and write access for 90 days; switch it to *Read only* if Claude should only look things up. Then click **Create token and show setup**.
2. Copy the command it shows and run it once in a terminal. It already contains your token and the right address, which is whatever address you opened TestHub on:

   ```
   claude mcp add --transport http testhub http://localhost:5173/api/mcp --header "Authorization: Bearer thp_…"
   ```

   Don't paste the token into a chat with Claude.
3. Run `claude mcp list`. It should say `testhub: … ✓ Connected`.

**For a team repository**, the **Team repo (.mcp.json)** tab gives a file to commit at the top of the repo. It holds no secret; the token comes from each person's environment:

```json
{
  "mcpServers": {
    "testhub": {
      "type": "http",
      "url": "http://localhost:5173/api/mcp",
      "headers": { "Authorization": "Bearer ${TESTHUB_TOKEN}" }
    }
  }
}
```

Each person saves their own token once:
- Windows: `setx TESTHUB_TOKEN "thp_…"`
- macOS/Linux: `export TESTHUB_TOKEN="thp_…"` in `~/.zshrc` or `~/.bashrc`

They then open a new terminal, start Claude Code in the repo, and approve the testhub server. Claude Code fills in `${TESTHUB_TOKEN}` from the environment; this was checked with Claude Code 2.1 on 2026-12-04.

Things to ask Claude:

- "What failed in the last run of Matter Manager?"
- "What's assigned to me?" or "How far along is MM-R4?"
- "Create a run of the Billing suite called Billing retest and assign it to Tess."
- "Mark MM-12 as failed in MM-R4 with the comment 'total excludes tax', and report an issue for it."
- "Which requirements in Matter Manager have failing tests?"
- "Create a suite called Payments v2 with sections Cards and Refunds, and move MM-6 and MM-7 into Cards."
- "Put MM-R4 and MM-R5 in a test plan called Release 2, then lock MM-R4."
- "Mark every untested case in MM-R5 as passed", "Resolve MM-I3 with the comment 'fixed in 2.4'".
- "Add Tess to Billing Portal as a Tester" or "Invite sam@example.com as a Tester on Matter Manager" (admins).

Claude can do what you can do in the app (Phase 4A), using 59 tools (merged from 71 in Phase 4D, so look-alike tools are one tool):
- **25 that only read:**
  - `get` shows any item by its key: a case, run, plan, issue or requirement;
  - search across projects (Phase 4B), and a comparison of all your projects and flaky tests (Phase 4C);
  - projects, suites, cases and their history, runs and one case's results, failures, plans, issues, requirements, comments, members, activity, notifications, my work and statuses;
  - for admins, the recycle bin and invitations.
- **32 that change things:**
  - suites, sections and cases, with every case field: type, estimate, custom fields by name, references, IDs, Automated, User story;
  - bulk edits and moves;
  - runs: edit, lock or unlock (`lock_run`), add or remove cases, record results (`add_results`, for one case or many), edit your own results;
  - plans, issues (with estimate and time spent) and their status, linking or unlinking an issue to a result (`link_issue`), requirements and their linked cases, comments;
  - for admins: projects, members, invitations, deactivating people, restoring from the recycle bin.
- **2 that delete:**
  - `delete` takes several items at once: keys of cases, runs, plans, issues and requirements, plus suites and sections by name. It moves them all to the recycle bin, where an admin can restore them, and reports each item on its own line.
  - `revoke_invite` can't be undone, but you can invite the person again.
  - Both are marked destructive, so Claude Code always asks before using them.

Left out on purpose: signing in, passwords and tokens (they need a browser session); CSV import and file uploads; drag-and-drop ordering; your own profile and notification settings; organisation configuration (custom fields, field sets, case types, roles, statuses, settings); and permanent deletes (purging the recycle bin, deleting a result or comment, deleting a project). A test (`test_every_write_route_has_a_tool_or_a_reason`) fails if a new API action has neither a tool nor a reason.

Claude Code asks before it uses a tool that changes something, unless you have allowed that tool.

### Claude or ChatGPT on the web (OAuth)

On Claude Team/Enterprise and ChatGPT Business/Enterprise, an admin adds TestHub **once, for everyone**. Each person then clicks **Connect**, signs in to TestHub and chooses **Read only** or **Read and write** on a consent page. Claude or ChatGPT then acts as that person, with their role. No token is pasted.

- The connector URL is `https://<TestHub address>/api/mcp`, with sign-in "OAuth" and automatic client registration. Profile › Connected apps › *How to connect* shows the exact address.
- **Claude:** Organization settings › Connectors › Add custom connector. **ChatGPT:** Workspace settings › Connectors › Create, with authentication "OAuth". The menu names may differ slightly; check them at the first deployment.
- Both need TestHub on a public HTTPS address (Phase 5F). Only redirect hosts in `OAUTH_REDIRECT_HOSTS` may register: claude.ai, claude.com, chatgpt.com and loopback.
- Each connection shows in **Profile › Connected apps** and in **Admin › API tokens › Connected apps**, with **Disconnect**. The organisation rules for tokens and Claude apply to connections too.
- **Data:** confirm with the company that sending test data to Anthropic and OpenAI is allowed before connecting.

Claude Code can use OAuth too, locally:

```
claude mcp add --transport http testhub-oauth http://localhost:5173/api/mcp
```

Then run `/mcp` in Claude Code, choose testhub-oauth › Authenticate, and approve in the browser.

## Phase 3B: manual check (Claude over MCP)

1. Create a read-only token and connect Claude Code as above. Ask "what failed in the last run of Matter Manager?" Compare the answer with that run's **Cases** tab filtered to *Failed*.
2. Ask Claude to create a run. With the read-only token it is refused, and the refusal says to make a read-and-write token.
3. With a read-and-write token, ask "create a run of the Billing suite and assign it to Tess". The run appears in **Test Runs** with every Billing case assigned to Tess. **Admin › Audit log** shows it under your name.
4. Connect with a Tester's token and ask for a run. TestHub refuses it, because the Tester role has no Test runs › Edit permission.
5. Give a name that matches more than one run (for example "Sprint"). Claude lists the matching runs and asks which one you mean.
6. Without a token: `curl -i -X POST http://localhost:5173/api/mcp` returns 401 with `WWW-Authenticate: Bearer`.

## Phase 4A: manual check (Claude can do what the app does)

1. With a read-and-write admin token, ask Claude: "create a suite called Matter Manager copy with a section Smoke, add a copy of MM-1 there, and mark it automated with user story JIRA-101". In **Test Cases** the new suite and section appear, and the case shows **Automated: Yes** and the user story.
2. Ask Claude to delete that suite. Claude Code asks first, because the tool is marked destructive. The suite moves to **Admin › Recycle bin**. Ask Claude to restore it and it comes back with its cases.
3. Ask Claude to make a test plan from two runs, lock one run, and mark every untested case in the other as passed. Check **Test Plans** and the run pages.
4. Ask Claude to resolve an issue with a comment, and to link cases to a requirement. Check the issue's history and the requirement's Cases tab.
5. With a Tester's token, ask Claude to invite someone or create a project. It's refused: admin only.
6. With a read-only token, ask Claude to delete something. It's refused, and the refusal says to use a read-and-write token.

**Automated and User story on test cases** (added 2026-12-04):
- Every case has **Automated** (Yes/No) and **User story** (a ticket ID or link). Both are in the case form, below Type and Priority.
- The detail pane shows them. A user story that is a web address opens in a new tab.
- Changing them doesn't create a new case version, just like External ID.
- The case list has an **Any automation / Automated / Manual** filter, and a robot icon next to the key of automated cases.
- **Set automated…** in the bulk bar changes many cases at once.
- CSV export adds *Automated* and *User story* columns. Import reads them back: Yes/No/True/False/Automated/Manual.
- Searching for a user story's exact ID finds its cases.

## Phase 4B: manual check (search and Connect Claude)

1. Press **Ctrl K** (⌘K on a Mac), or click the search box at the top. Type a key such as `MM-R2` and press Enter: the run opens.
2. Type a word such as "invoice". Results are grouped into test cases, runs, plans, issues, requirements and projects, at most 5 of each, from every project you can see. ↑/↓ move the selection, Enter opens it and Esc closes the box.
   - Exact External IDs, Automation IDs, user stories and requirement External IDs are found too.
   - With an empty box, **Recent** lists the last 8 things you opened from search.
3. Sign in as a Tester and search the same word. There is no Requirements group, because the Tester role can't see requirements. Someone who isn't a member of a project never sees its items.
4. In Claude Code ask "find anything about refunds". Claude uses the new `search` tool.
5. **Profile › API tokens › Connect Claude**: follow the steps above; `claude mcp list` shows ✓ Connected. Try the **Team repo** tab with `TESTHUB_TOKEN` set.

## Phase 4C: manual check (overview, automation and CSV export)

1. In the sidebar, under General, open **Overview** (shown when your role includes Dashboard › View in at least one project). Every such project is one row: test cases, % automated, active and overdue runs, results, % passed, failed and open issues. Click a column heading to sort; switch between 7, 30 and 90 days.
   - The **People** table shows each person's results in the period and the cases still waiting for them in active runs (untested or retest), with their estimate.
   - The download icon on each table saves it as CSV.
2. Open a project dashboard.
   - The **Test cases** tile shows how many are automated.
   - **Automation by suite** shows each suite's share of automated cases.
   - **Test cases and coverage** shows cases by priority and type, and how many requirements have no test cases. That link opens Requirements with **Only without test cases** ticked.
3. Every dashboard card has a download icon next to "Show as table". The CSV holds the same numbers as the card. Run dashboards have it too (burndown, sections, failure rate, workload).
4. In the **Execution matrix**, cases that both passed and failed in the shown runs get a **Flaky** badge. Tick **Only flaky cases** to see just those; the matrix download keeps your filters.
5. Sign in as a Tester: there is no Overview link, because Testers don't have Dashboard › View.
6. In Claude Code ask "compare all my projects for the last 30 days" and "which tests are flaky in Matter Manager?". Claude uses `compare_projects` and `flaky_tests`.

## Phase 4D: manual check (PDF run report and fewer Claude tools)

1. Open any run and click **PDF** in the header. The button shows "Preparing PDF…" for a few seconds, then `MM-R…-run-report-<date>.pdf` downloads.
2. Open the PDF. It contains:
   - the summary tiles and the status bar with counts;
   - details and a burndown chart (for runs at least 2 days old);
   - breakdown by section, failure rate by suite and workload;
   - failed and blocked cases, with their latest comment and linked issues;
   - every case in the run, on its own page.
3. Sign in as a Tester and download the same run's PDF. The workload shows "hidden" for other people's time, like the screen does.
4. A role without Test cases › View (need to know) gets only the cases assigned to them.
5. PDFs are kept 1 day (shortened from 7 on 2026-12-07: nothing lists old reports, so they're only for the download that follows). After that the download link says the PDF has expired: click **PDF** again.
6. In Claude Code:
   - ask "show me MM-7 and MM-I1": it uses `get`;
   - ask "lock MM-R5, then unlock it": it uses `lock_run`;
   - ask "delete issues MM-I9 and MM-I10 and run MM-R7": it uses one `delete` call;
   - ask it to restore them from the recycle bin.

## Phase 4E: manual check (issues and custom statuses)

1. **Issues › New issue:** set an estimate (minutes) and attach a screenshot before saving. The issue panel shows the estimate and the file. **Edit** it and set time spent; **History** says "changed the time spent to 45m". The list gains an **Estimate / spent** column.
2. An issue takes up to 5 files. A role with only Issues › View can open them but not add or remove them.
3. Tick two issues and click **Delete** in the bar. Both move to **Admin › Recycle bin**, each showing who deleted it. Testers don't see the checkboxes (they have no Issues › Delete).
4. **Admin › Statuses › Add status:** add "Deferred", tick **Final**.
   - It appears in the run's result buttons. Recording it raises the run's % complete, but never % passed or failed. Requirements count it as in progress.
   - **Deactivate** it: it leaves the result buttons and moves to **Inactive**, while results already recorded still show "Deferred". **Reactivate** brings it back.
   - Up to 5 custom statuses. The built-in five can be renamed and recoloured but keep their meaning.
5. **Notifications:** the bell polls a small summary every 30 seconds while the tab is visible and loads the list only when something changed. Mention someone in a comment; within 30 seconds their bell shows it. Polling is kept on purpose; live push (server-sent events) would need long-lived connections and a message fan-out between API servers, which isn't worth it for a bell that may be 30 seconds late.
6. **Filters (checked across the app on 2026-12-04):**
   - Searching for `%` or `_` finds those characters literally, and searching descriptions ignores HTML tags (searching "strong" no longer matches bold text).
   - A key from another project (`PP-3` while in MM) no longer matches a case with the same number.
   - The people filters (Issues, Activity) and the issue assignee list include org admins, not only project members.
   - **Admin › Audit log** with an area filter includes bulk actions (`cases.bulk_*`), and has the Statuses and Settings areas.
   - The case search box follows the URL (Back/Forward), and Requirements › Uncovered stays ticked after a reload.

## Phase 5A: manual check (ready for the internet)

Use devadmin@cloudlex.com and a private window for a person you invite.

1. **Login page:** there is no sign-up link, only "Ask an administrator to invite you", and a **Forgot password?** link. http://localhost:5173/signup shows nothing.
2. **Built-in admin:** the first sign-in opens **Choose a new password**, and nothing else works until it is changed. In **Admin › Users** the row says **Built-in**, with no buttons.
3. **Password rules:** accepting an invite with `password123` is refused. Passwords need at least 10 characters, can't be common, and can't contain the email name.
4. **Forgot password:** enter the invited person's email. Mailpit gets a link that works once, for 1 hour. Using it signs them in and signs them out everywhere else.
5. **Lockout:** 10 wrong passwords show "Too many failed sign-ins". The right password is also refused until 15 minutes pass. The person gets an email. In **Admin › Users** the row shows **Locked until …** with **Unlock**.
6. **Send reset link** (Admin › Users): the person gets a link that lasts 24 hours. The admin never sees the link.
7. **Admin › Settings › API tokens and Claude:**
   - with **Read-only tokens only**, Profile › API tokens offers only read-only tokens;
   - with **Allow Claude (MCP)** off, Claude Code answers "Claude access is turned off for your organisation", while the same token still works for the API;
   - with **Allow API tokens** off, every token stops working.
   Turn them back afterwards.
8. **Admin › API tokens** lists everyone's tokens, and **Revoke** stops one at once.

## Phase 5B: manual check (OAuth for Claude and ChatGPT)

1. In Claude Code, add `testhub-oauth` as shown in [Connect Claude](#claude-or-chatgpt-on-the-web-oauth), then run `/mcp` › testhub-oauth › **Authenticate**. The browser opens TestHub. Sign in if asked: you land on **Connect an app on this computer (…) to TestHub**, with your name and organisation.
2. Leave **Read only** and click **Allow**. Claude Code says it is connected. Asking "list my projects" works, while asking it to create something answers "This token is read-only".
3. **Profile › Connected apps** shows the connection. **Disconnect** stops it at once: the next Claude request asks you to authenticate again.
4. Run Authenticate again and click **Deny**: Claude Code reports that access was denied. Opening the same consent link again says **Already answered**.
5. As devadmin, turn **Allow Claude (MCP)** off in Admin › Settings. A new connection shows "Claude access is turned off…" with only **Back to …**, and existing connections stop. Turn it back on.
6. **Admin › API tokens › Connected apps** lists everyone's connections. **Disconnect** stops one, and the audit log shows `oauth.disconnected`.

## Phase 4F: manual check (reports, run assignment, extension)

1. As an admin, open **Reports** in the sidebar. Create a **Project summary** PDF and a **Run report** CSV; each shows *Ready* under *Your recent reports*, and **Download** gives a PDF and a zip.
2. As a Tester, there is no Reports link, `/reports` says there are none for you, and a run page has no **PDF** button.
3. Project dashboards and Overview have no download icons.
4. **New test run › Pick cases**: set *Rows per page* to 25, drag down across several checkboxes, then Shift-click another row. **Next: assign testers**: drag-select a few, *Assign selected to* a tester, then *Assign all unassigned to* yourself. Create: the run shows those assignees and the tester gets one notification.
5. On a run with more than 25 cases, page through it and drag-select rows to **Assign**.
6. In the extension, open a case whose steps have lists, bold or a table: they look as on the web. In the result form, **Screenshot** opens Chrome's picker; pick a tab and the picture is added. Cancelling adds nothing.

## Phase 5C: manual check (browser extension)

Build it first, if `extension/dist` is missing or old:

```sh
docker run --rm -v "$PWD:/repo" -w /repo/extension node:22-alpine sh -c "npm install && npm run build && npm run zip -- /repo/web/public/extension"
```

1. Open **Profile › Browser extension** and download the zip; or skip the download and use `extension/dist`.
2. Install it:
   - open `chrome://extensions` (or `edge://extensions`) and turn on **Developer mode**;
   - click **Load unpacked** and choose the unzipped folder;
   - pin **TestHub** and click it. The side panel opens.
3. Click **Sign in**. There is no address to type, because the development build signs in to `localhost:5173`. A TestHub window opens with **Sign in to the TestHub browser extension**. It has no read-only choice. Click **Allow**.
4. Pick a project and a run. The cases are grouped by suite and section. **Assigned to me**, the status filter and the search work.
5. **Quick status:** tick a section and one more case, choose **Set result › Blocked**, then **Apply**. All of them turn Blocked.
6. **Full result:** click a case title. In **Add result**:
   - choose **Failed**;
   - type a comment with `@` and pick a colleague from the list;
   - fill in **Time taken (min)**;
   - take a screenshot with Win+Shift+S, click the panel and press Ctrl+V; click **Attach** for another file.

   Click **Save result**. The result appears under Results. In TestHub the result has the files, and the colleague gets a bell notification and an email (Mailpit) linking to it. On the web, the result comment box also offers `@`.
7. **Assign:** tick 2 cases and choose **Assign to… › you**. They show "Me" and appear under **Assigned to me**. Tick one and choose **Nobody** to unassign it. People whose role can't edit runs don't see Assign to….
8. **New run:** tick one section, then **Create run**. The new run opens.
9. Lock that run in TestHub. In the panel it shows **This run is locked** and has no checkboxes.
10. As devadmin, go to Admin › Settings:
   - turn **Allow Claude (MCP)** off: the extension still works;
   - turn **Allow the browser extension** off: the panel says it's turned off and offers **Try again** and **Sign out**.

   Turn both back on, then click **Try again**: it works again.
11. **A tester's view:** add a Tester to the project and assign them 2 cases. Signed in as them, in the extension and on the web run page:
    - only their 2 cases can be ticked;
    - others' cases show who has them;
    - opening someone else's case on the web shows "Only they or a Lead can record results";
    - there's no New run and no Assign to….
12. **Profile › Connected apps** lists **TestHub browser extension**. **Disconnect** signs the panel out on its next request.
13. **Update notice:** change any file in `extension/src` and run the build command above again, but don't reload the extension. Reopen the panel: it shows **A new version of the extension is available**. **Download it** opens Profile › Browser extension. Reload the extension in `chrome://extensions` and the notice is gone.

### Which TestHub the extension signs in to

The address is built into the extension when it is built. The build reads `.env` (a shell variable wins) and uses `TESTHUB_URL` if it is set, otherwise `WEB_URL`, otherwise `http://localhost:5173`. The build prints the address it used: `TestHub extension -> …`.

| Case | What to do |
|---|---|
| Production (cloudlex) | After deployment, set the production `WEB_URL` in the production config. The extension follows it automatically, so no separate setting is needed. |
| Local, against localhost | Nothing. The local `.env` has `WEB_URL=http://localhost:5173`. |
| Local, against production | Add `TESTHUB_URL=https://<production address>` to `.env`. Delete the line to switch back to localhost. |

After changing it, rebuild the extension and press reload on it in `chrome://extensions`.

See [extension/README.md](extension/README.md) for the permissions and for development.

## Future scope
These were decided against for now (2026-12-04) and may come back later:
- A calendar of run deadlines, with an iCal feed for Outlook or Google Calendar.
- Integrations: Azure DevOps (work items and bugs), importing Playwright, JUnit or CLI test results, Teams and Slack notifications, and webhooks.
- A short help box at the top of every page that each person can close (dropped from 4B on 2026-12-04).
- A collapsible sidebar and a phone layout, including a less cramped case table when the case detail pane is open (dropped from 4B on 2026-12-04).
- A report builder with saved reports (dropped from 4C on 2026-12-04, because the dashboards, the Overview and CSV export cover what the QA team needs today). It comes back if the team asks for it at Gate E.

## Production (Phase 5D)

Production is one Azure Container App with two containers built from the same image, [Dockerfile.prod](Dockerfile.prod):
- `web` serves the API, OAuth, MCP, the built web app and the extension zip;
- `worker` runs the background jobs.

A Container Apps job called `migrate` runs once per release. The app sleeps after 5 idle minutes and runs 1 to 3 copies (more when busy). While a job runs, the worker keeps it awake, and every job has a time limit, so a stuck job can't keep it awake for ever.

[infra/README.md](infra/README.md) has the Azure resources, the costs and the first deployment, step by step. Nothing is created in Azure without the owner's OK.

### Check the production image on this machine

```
docker compose -f docker-compose.yml -f docker-compose.prodcheck.yml --profile prodcheck up -d --build
```
This starts the production image at http://localhost:8080 on its own database (`testhub_prodcheck`), using the local Postgres, Azurite and Mailpit. Set `ORG_ADMIN_PASSWORD` in `.env` or the shell to get a built-in admin. Stop it with the same command and `down` in place of `up -d --build`.

If Docker can't reach PyPI reliably, download the Linux packages on Windows first and build from them:
```
docker build -f Dockerfile.prod --build-context wheels=<folder> --build-arg PIP_OFFLINE=1 --build-arg TESTHUB_URL=http://localhost:8080 -t testhub-prod:local .
```
Download them with `pip download --no-deps --platform manylinux_2_28_x86_64 --python-version 3.12 --only-binary=:all: -d <folder> ...` for each package in a `pip freeze` of the API container. Then start the stack with `--no-build`.

Checked on 2026-12-09:
- **Smoke test, 19/19 passed:** sign-in with the forced password change, an upload to blob storage, the worker's PDF, the invite email, OAuth and MCP discovery, the extension zip, and no CSP errors.
- **Cold start to healthy:** 5–6 s.
- **Stop (SIGTERM):** clean in 2 s.
- **After waking:** an email queued while asleep is sent, and a job cut off by the stop is marked failed.

### Settings that differ in production

These are all set by the Bicep files; secrets come from Key Vault.

| Setting | Production |
|---|---|
| `DB_HOST`, `DB_NAME`, `DB_OWNER_USER`, `DB_OWNER_PASSWORD`, `APP_DB_PASSWORD` | Used to build both database addresses, with `?ssl=require` (`DB_SSL=disable` only locally). |
| `STORAGE_ACCOUNT_URL` | Blob storage through the managed identity. Links are signed with a user delegation key; there are no account keys. |
| `SMTP_*`, `EMAIL_FROM` | SendGrid: `smtp.sendgrid.net:587`, STARTTLS, user `apikey`, a TestHub-only key with Mail Send access only, and a verified sender. Turn click tracking off. |
| `WEB_URL`, `CORS_ORIGINS`, `COOKIE_SECURE=true` | `CORS_ORIGINS` must be exactly `["<WEB_URL>"]`. |
| `STATIC_DIR`, `EXTENSION_DIR` | Where the image keeps the built web app and the extension. |
| `KEEP_AWAKE_URL` | `<WEB_URL>/health`. The worker pings it every minute while a job runs. |

In production, TestHub refuses to start if any of these is unsafe: the Azurite key, Mailpit, an empty built-in admin password, wrong CORS settings, insecure cookies, or `http` addresses.
