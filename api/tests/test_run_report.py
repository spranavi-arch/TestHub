"""4D: the PDF run report, built by a background job, downloaded through a short-lived link."""

from datetime import UTC, datetime, timedelta

import pytest

import app.core.run_report as run_report
from app.core import storage
from app.core.jobs import run_pending_jobs
from tests.helpers import API, add_user, role_ids, signup
from tests.test_runs import add_result, make_run, me_id, proj, run_cases, statuses  # noqa: F401 - fixture

__all__ = ["proj"]


@pytest.fixture
def rendered(monkeypatch):
    """The HTML of every report built during the test (the PDF is still made and stored)."""
    pages: list[str] = []
    real = run_report.render_pdf

    def capture(html: str) -> bytes:
        pages.append(html)
        return real(html)

    monkeypatch.setattr(run_report, "render_pdf", capture)
    return pages


async def ask(client, run_id) -> str:
    r = await client.post(f"{API}/runs/{run_id}/report")
    assert r.status_code == 202, r.text
    return r.json()["job_id"]


async def job(client, job_id) -> dict:
    r = await client.get(f"{API}/jobs/{job_id}")
    assert r.status_code == 200, r.text
    return r.json()


async def test_report_is_built_and_downloaded(client, proj, make_client, rendered):  # noqa: F811
    pid, s = proj["pid"], await statuses(client)
    run = await make_run(client, pid, name="Sprint 9", description="Release candidate")
    rcs = {c["title"]: c for c in await run_cases(client, run["id"])}
    await add_result(client, rcs["Create a task"]["id"], s["passed"]["id"], time_spent_min=20)
    failed = (await add_result(client, rcs["Send invoice"]["id"], s["failed"]["id"], comment="<p>Total is <b>off</b> by 1 &amp; more</p>")).json()
    issue = (await client.post(f"{API}/projects/{pid}/issues", json={"title": "Invoice total wrong"})).json()
    r = await client.post(f"{API}/results/{failed['results'][0]['id']}/issues", json={"issue_id": issue["id"]})
    assert r.status_code in (200, 201), r.text

    job_id = await ask(client, run["id"])
    queued = await client.get(f"{API}/jobs/{job_id}/download", follow_redirects=False)
    assert queued.status_code == 409  # not built yet
    assert await run_pending_jobs() >= 1
    done = await job(client, job_id)
    assert done["status"] == "done", done
    assert done["result"]["filename"] == f"MM-R1-run-report-{datetime.now(UTC).date().isoformat()}.pdf"
    assert (await storage.get_bytes(done["result"]["blob"]))[:4] == b"%PDF"

    [html] = rendered
    assert "MM-R1 Sprint 9" in html and "Release candidate" in html
    assert "Total is off by 1 &amp; more" in html  # the comment as plain text, escaped once
    assert "MM-I1 Invoice total wrong" in html
    for title in ("Create a task", "Edit a task", "Send invoice"):
        assert title in html
    assert "20m" in html  # the admin sees time spent

    r = await client.get(f"{API}/jobs/{job_id}/download", follow_redirects=False)
    assert r.status_code == 307 and done["result"]["blob"] in r.headers["location"]

    # Someone else (not an admin) can't see the job or download it.
    roles = await role_ids(client)
    lee = make_client()
    await add_user(client, lee, "Lee Lead", [(pid, roles["Lead"])])
    assert (await lee.get(f"{API}/jobs/{job_id}/download", follow_redirects=False)).status_code == 404
    # Another organisation can't either.
    other = make_client()
    await signup(other, org="Org B", name="Bea")
    assert (await other.get(f"{API}/jobs/{job_id}/download", follow_redirects=False)).status_code == 404
    assert (await other.post(f"{API}/runs/{run['id']}/report")).status_code == 404

    # Kept for a day; after that the file is deleted and the download says so.
    assert await run_report.expire_reports(now=datetime.now(UTC) + timedelta(hours=12)) == 0
    assert await run_report.expire_reports(now=datetime.now(UTC) + timedelta(days=1, hours=1)) == 1
    r = await client.get(f"{API}/jobs/{job_id}/download", follow_redirects=False)
    assert r.status_code == 409 and "expired" in r.json()["detail"]


async def test_report_follows_the_screen_rules(client, proj, make_client, rendered):  # noqa: F811
    pid, s = proj["pid"], await statuses(client)
    roles = await role_ids(client)
    tess = make_client()
    await add_user(client, tess, "Tess Tester", [(pid, roles["Tester"])])
    contractor = make_client()
    r = await client.post(
        f"{API}/admin/roles", json={"name": "Contractor", "permissions": ["project.view", "test_run.view", "report.view"]}
    )
    await add_user(client, contractor, "Cora Contractor", [(pid, r.json()["id"])])

    run = await make_run(client, pid)
    items = await run_cases(client, run["id"])
    await client.post(f"{API}/runs/{run['id']}/assign", json={"run_case_ids": [items[1]["id"]], "assignee_id": await me_id(contractor)})
    await add_result(client, items[0]["id"], s["failed"]["id"], time_spent_min=45)

    # Reports are for people with Reports › View: a Tester and a new organisation's Lead get 403.
    assert (await tess.post(f"{API}/runs/{run['id']}/report")).status_code == 403
    lee = make_client()
    await add_user(client, lee, "Lee Lead", [(pid, roles["Lead"])])
    assert (await lee.post(f"{API}/runs/{run['id']}/report")).status_code == 403

    # Need to know: only the contractor's own case is listed.
    job_id = await ask(contractor, run["id"])
    await run_pending_jobs()
    assert (await job(contractor, job_id))["status"] == "done"
    html = rendered[-1]
    assert "Edit a task" in html and "Create a task" not in html and "Send invoice" not in html
    assert "All cases assigned to you" in html

    # Losing access before the job runs fails the job with a clear message.
    job_id = await ask(contractor, run["id"])
    r = await client.put(f"{API}/projects/{pid}/members", json={"members": [{"user_id": await me_id(tess), "role_id": roles["Tester"]}]})
    assert r.status_code == 200, r.text
    await run_pending_jobs()
    failed = (await client.get(f"{API}/jobs/{job_id}")).json()
    assert failed["status"] == "failed" and "no longer" in failed["error"], failed


async def test_render_handles_an_empty_run_and_markup(client, proj, rendered):  # noqa: F811
    run = await make_run(client, proj["pid"], name="<script>alert(1)</script>")
    await ask(client, run["id"])
    await run_pending_jobs()
    html = rendered[-1]
    assert "<script>alert" not in html and "&lt;script&gt;" in html
