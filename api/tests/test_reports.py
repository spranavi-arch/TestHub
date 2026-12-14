"""4F: the Reports section. Reports are built by a background job as PDF or CSV (a zip when there
are several tables), need Reports › View, and follow the same screen rules as the dashboards."""

import csv
import io
import zipfile

from app.core import storage
from app.core.jobs import run_pending_jobs
from tests.helpers import API, add_user, create_project, role_ids, signup
from tests.test_overview import automate
from tests.test_repository import make_case, make_section, make_suite
from tests.test_runs import add_result, make_run, me_id, proj, run_cases, statuses  # noqa: F401 - fixture

__all__ = ["proj"]


def parse_csv(data: bytes) -> list[list[str]]:
    text = data.decode("utf-8")
    assert text.startswith("﻿")  # Excel opens it as UTF-8
    return list(csv.reader(io.StringIO(text.lstrip("﻿"))))


async def build(client, **body) -> tuple[dict, bytes]:
    """Asks for a report, runs the worker, and returns (job result, file bytes)."""
    r = await client.post(f"{API}/reports", json=body)
    assert r.status_code == 202, r.text
    job_id = r.json()["job_id"]
    await run_pending_jobs()
    job = (await client.get(f"{API}/jobs/{job_id}")).json()
    assert job["status"] == "done", job
    return job["result"] | {"job_id": job_id}, await storage.get_bytes(job["result"]["blob"])


def tables(data: bytes) -> dict[str, list[list[str]]]:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return {name: parse_csv(z.read(name)) for name in z.namelist()}


async def reporter_role(client, extra=()) -> str:
    r = await client.post(
        f"{API}/admin/roles",
        json={"name": "Reporter", "permissions": ["project.view", "test_run.view", "test_case.view", "report.view", *extra]},
    )
    assert r.status_code == 201, r.text
    assert "dashboard.view" in r.json()["permissions"]  # Reports › View brings Dashboard › View
    return r.json()["id"]


async def test_who_may_create_reports(client, proj, make_client):  # noqa: F811
    pid = proj["pid"]
    roles = await role_ids(client)
    tess, lee, rita = make_client(), make_client(), make_client()
    await add_user(client, tess, "Tess Tester", [(pid, roles["Tester"])])
    await add_user(client, lee, "Lee Lead", [(pid, roles["Lead"])])
    await add_user(client, rita, "Rita Reporter", [(pid, await reporter_role(client))])

    t = (await client.get(f"{API}/reports/types")).json()
    assert [x["type"] for x in t["types"]] == [
        "run", "project_summary", "execution_history", "traceability", "defects", "team_activity", "project_comparison",
    ]
    assert [p["key"] for p in t["projects"]] == ["MM"] and t["projects"][0]["can_issues"]

    body = {"type": "project_summary", "project_id": pid, "format": "csv"}
    for who in (tess, lee):  # Testers, and a new organisation's Leads, have no Reports › View
        assert (await who.get(f"{API}/reports/types")).json() == {"types": [], "projects": []}
        assert (await who.post(f"{API}/reports", json=body)).status_code == 403
        assert (await who.post(f"{API}/reports", json={"type": "team_activity"})).status_code == 403
    r = await rita.get(f"{API}/reports/types")
    assert [p["key"] for p in r.json()["projects"]] == ["MM"]
    assert not r.json()["projects"][0]["can_issues"]
    await build(rita, **body)
    # The Reporter role has no Issues › View or Requirements › View.
    assert (await rita.post(f"{API}/reports", json={"type": "defects", "project_id": pid})).status_code == 403
    assert (await rita.post(f"{API}/reports", json={"type": "traceability", "project_id": pid})).status_code == 403

    # The scope must be given.
    assert (await client.post(f"{API}/reports", json={"type": "run"})).status_code == 422
    assert (await client.post(f"{API}/reports", json={"type": "defects"})).status_code == 422
    # Another organisation sees nothing of ours.
    other = make_client()
    await signup(other, org="Org B", name="Bea")
    assert (await other.post(f"{API}/reports", json=body)).status_code == 404

    # Your recent reports are your own.
    mine = (await rita.get(f"{API}/reports/recent")).json()
    assert [(x["title"], x["status"], x["expired"]) for x in mine] == [("Project summary", "done", False)]
    assert mine[0]["filename"].endswith(".zip")
    assert (await client.get(f"{API}/reports/recent")).json() == []
    assert (await tess.get(f"{API}/jobs/{mine[0]['job_id']}/download", follow_redirects=False)).status_code == 404


async def test_project_comparison_and_team_activity(client, proj, owner_engine, make_client):  # noqa: F811
    from sqlalchemy import text

    pid, s = proj["pid"], await statuses(client)
    me = await me_id(client)
    await automate(client, pid, [proj["cases"][0]["id"]])
    run = await make_run(client, pid, assignee_id=me)
    rcs = {c["title"]: c for c in await run_cases(client, run["id"])}
    await add_result(client, rcs["Create a task"]["id"], s["passed"]["id"])
    await add_result(client, rcs["Send invoice"]["id"], s["failed"]["id"])
    late = await make_run(client, pid, name="Late")
    async with owner_engine.begin() as conn:
        await conn.execute(text("UPDATE test_runs SET deadline = current_date - 3 WHERE id = :id"), {"id": late["id"]})
    await client.post(f"{API}/projects/{pid}/issues", json={"title": "Bug"})
    other = await create_project(client, key="OP", name="Other project")
    section = await make_section(client, (await make_suite(client, other["id"], "Main"))["id"], "General")
    await make_case(client, other["id"], section["id"], "Lonely case")
    await create_project(client, key="EV", name='=HYPERLINK("http://x")')

    result, data = await build(client, type="project_comparison", days=7, format="csv")
    assert result["content_type"] == "text/csv" and result["filename"].startswith("projects-last-7-days-")
    rows = parse_csv(data)
    assert rows[0][:3] == ["Key", "Project", "Cases"]
    mm = next(r for r in rows if r[0] == "MM")
    assert mm[:5] == ["MM", "Matter Manager", "3", "1", "33"]
    assert mm[5:] == ["2", "1", "2", "1", "1", "50", "1"]
    assert next(r for r in rows if r[0] == "OP")[-2] == ""  # no results: blank pass rate
    assert next(r for r in rows if r[0] == "EV")[1].startswith("'=")  # cells can't run formulas

    _, data = await build(client, type="team_activity", format="csv")
    people = parse_csv(data)
    assert people[0] == ["Person", "Results", "Remaining cases", "Remaining estimate (min)", "Projects"]
    assert people[1][0] == "Admin A" and people[1][1:3] == ["2", "1"]

    # Someone with Reports › View in MM only (and Tester in OP) gets MM only.
    rita = make_client()
    roles = await role_ids(client)
    await add_user(client, rita, "Rita Reporter", [(pid, await reporter_role(client)), (other["id"], roles["Tester"])])
    _, data = await build(rita, type="project_comparison", format="csv")
    assert [r[0] for r in parse_csv(data)[1:]] == ["MM"]

    # The PDF.
    result, data = await build(client, type="project_comparison", format="pdf")
    assert data[:4] == b"%PDF" and result["content_type"] == "application/pdf"


async def test_project_summary_and_execution_history(client, proj):  # noqa: F811
    pid, s = proj["pid"], await statuses(client)
    await automate(client, pid, [proj["cases"][0]["id"], proj["cases"][2]["id"]])
    for status in ("failed", "passed", "failed"):
        run = await make_run(client, pid, name=f"Run {status}")
        rcs = {c["title"]: c for c in await run_cases(client, run["id"])}
        await add_result(client, rcs["Create a task"]["id"], s[status]["id"])  # flips: flaky
        await add_result(client, rcs["Send invoice"]["id"], s["failed"]["id"])  # always fails

    result, data = await build(client, type="project_summary", project_id=pid, days=7, format="csv")
    assert result["content_type"] == "application/zip" and result["filename"].startswith("MM-project-summary-")
    t = tables(data)
    assert list(t) == [
        "01-results-per-day.csv", "02-status-of-active-runs.csv", "03-failure-rate-by-suite.csv", "04-workload.csv",
        "05-automation-by-suite.csv", "06-cases-by-priority-and-type.csv",
    ]
    daily = t["01-results-per-day.csv"]
    assert daily[0] == ["Date", "Passed", "Failed", "Blocked", "Retest", "Untested", "Total"]
    assert len(daily) == 8 and daily[-1][1:3] == ["1", "5"] and daily[-1][-1] == "6"
    assert t["05-automation-by-suite.csv"] == [
        ["Suite", "Cases", "Automated", "Manual", "Automated (%)"], ["Tasks", "2", "1", "1", "50"],
        ["Billing", "1", "1", "0", "100"], ["All suites", "3", "2", "1", "67"],
    ]
    # The same numbers as the dashboard.
    d = (await client.get(f"{API}/projects/{pid}/dashboard", params={"days": 7})).json()
    assert sum(x["failed"] for x in d["failure_by_suite"]) == sum(int(r[1]) for r in t["03-failure-rate-by-suite.csv"][1:])

    _, data = await build(client, type="execution_history", project_id=pid, flaky_only=True, format="csv")
    rows = parse_csv(data)
    assert rows[0] == ["Case", "Title", "Suite", "MM-R1", "MM-R2", "MM-R3", "Failures", "Flaky"]
    assert rows[1:] == [["MM-1", "Create a task", "Tasks", "Failed", "Passed", "Failed", "2", "Yes"]]

    _, data = await build(client, type="project_summary", project_id=pid, format="pdf")
    assert data[:4] == b"%PDF"
    _, data = await build(client, type="execution_history", project_id=pid, format="pdf")
    assert data[:4] == b"%PDF"


async def test_traceability_and_defects(client, proj):  # noqa: F811
    pid, s = proj["pid"], await statuses(client)
    covered = (await client.post(f"{API}/projects/{pid}/requirements", json={"name": "Tasks work"})).json()
    await client.post(f"{API}/projects/{pid}/requirements", json={"name": "Nobody tests this"})
    await client.put(f"{API}/requirements/{covered['id']}/cases", json={"case_ids": [proj["cases"][0]["id"]]})
    run = await make_run(client, pid)
    rcs = {c["title"]: c for c in await run_cases(client, run["id"])}
    failed = (await add_result(client, rcs["Create a task"]["id"], s["failed"]["id"])).json()
    issue = (await client.post(f"{API}/projects/{pid}/issues", json={"title": "Task form broken"})).json()
    await client.post(f"{API}/results/{failed['results'][0]['id']}/issues", json={"issue_id": issue["id"]})

    _, data = await build(client, type="traceability", project_id=pid, format="csv")
    rows = parse_csv(data)
    assert rows[0] == ["Requirement", "Name", "External ID", "Status", "Case", "Case title", "Latest result", "Issues", "How"]
    assert rows[1][:2] == ["MM-Q1", "Tasks work"] and rows[1][4:9] == ["MM-1", "Create a task", "Failed", "MM-I1", "Linked"]
    assert rows[2][:2] == ["MM-Q2", "Nobody tests this"] and rows[2][-1] == "No test cases"

    _, data = await build(client, type="defects", project_id=pid, days=7, format="csv")
    rows = parse_csv(data)
    assert rows[0] == ["Issue", "Title", "Status", "Priority", "Assignee", "Reported by", "Raised", "Found in"]
    assert rows[1][:3] == ["MM-I1", "Task form broken", "New"] and rows[1][-1] == "MM-R1 MM-1"

    for kind in ("traceability", "defects"):
        _, data = await build(client, type=kind, project_id=pid, format="pdf")
        assert data[:4] == b"%PDF"


async def test_run_report_through_reports(client, proj):  # noqa: F811
    pid, s = proj["pid"], await statuses(client)
    run = await make_run(client, pid, name="Sprint 9")
    await add_result(client, (await run_cases(client, run["id"]))[0]["id"], s["passed"]["id"])
    result, data = await build(client, type="run", run_id=run["id"], format="csv")
    t = tables(data)
    cases = t["01-cases.csv"]
    assert cases[0] == ["Case", "Title", "Suite", "Section", "Priority", "Status", "Assignee", "Last result"]
    assert len(cases) == 4 and {r[5] for r in cases[1:]} == {"Passed", "Untested"}
    result, data = await build(client, type="run", run_id=run["id"], format="pdf")
    assert data[:4] == b"%PDF" and result["filename"].startswith("MM-R1-run-report-")
    r = await client.get(f"{API}/jobs/{result['job_id']}/download", follow_redirects=False)
    assert r.status_code == 307


async def test_dashboard_downloads_are_gone(client, proj):  # noqa: F811
    pid = proj["pid"]
    run = await make_run(client, pid)
    for url in (
        f"{API}/overview/export.csv",
        f"{API}/projects/{pid}/dashboard/export.csv?card=daily",
        f"{API}/runs/{run['id']}/dashboard/export.csv?card=people",
    ):
        assert (await client.get(url)).status_code in (404, 405), url
    # The test case export stays.
    assert (await client.get(f"{API}/projects/{pid}/cases/export.csv")).status_code == 200
