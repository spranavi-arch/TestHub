"""Requirements: the derived status rule, links (explicit and through References), tags, External ID."""

import pytest

from app.core.tracking import clean_references, requirement_status
from tests.helpers import API, add_user, role_ids
from tests.test_repository import make_case
from tests.test_runs import add_result, make_run, proj, run_cases, statuses  # noqa: F401 - fixture

__all__ = ["proj"]


@pytest.mark.parametrize(
    "latest,expected",
    [
        ([], "not_tested"),
        ([None, None], "not_tested"),
        (["passed", "passed"], "passed"),
        (["passed", None], "in_progress"),
        (["passed", "retest"], "in_progress"),
        (["passed", "blocked"], "blocked"),
        (["blocked", "failed", "passed"], "failed"),
        (["failed", None], "failed"),
        ([None, "blocked"], "blocked"),
        (["retest"], "in_progress"),
    ],
)
def test_requirement_status_rule(latest, expected):
    assert requirement_status(latest) == expected


def test_clean_references():
    assert clean_references(["MM-Q1, JIRA-7", " mm-q1 ", "", "AB-1;AB-2"]) == ["MM-Q1", "JIRA-7", "AB-1", "AB-2"]


async def make_requirement(client, pid, name="Users can log in", **body):
    r = await client.post(f"{API}/projects/{pid}/requirements", json={"name": name} | body)
    assert r.status_code == 201, r.text
    return r.json()


async def test_requirement_status_follows_results(client, proj):  # noqa: F811
    pid = proj["pid"]
    cases = proj["cases"]
    req = await make_requirement(client, pid, tags=["Auth", "auth", "Release 2.4"], external_id="REQ-12")
    assert req["key"] == "MM-Q1" and req["tags"] == ["Auth", "Release 2.4"] and req["status"] == "not_tested"

    r = await client.put(f"{API}/requirements/{req['id']}/cases", json={"case_ids": [cases[0]["id"], cases[1]["id"]]})
    assert r.status_code == 200, r.text
    assert [c["key"] for c in r.json()["cases"]] == ["MM-1", "MM-2"] and r.json()["status"] == "not_tested"

    # A third case links itself through its References (by External ID, any case).
    third = await client.patch(f"{API}/cases/{cases[2]['id']}", json={"version_no": 1, "references": ["req-12", "JIRA-7"]})
    assert third.status_code == 200, third.text
    assert third.json()["references"] == ["req-12", "JIRA-7"]
    assert [x["key"] for x in third.json()["requirements"]] == ["MM-Q1"]
    detail = (await client.get(f"{API}/requirements/{req['id']}")).json()
    assert {c["key"]: c["via"] for c in detail["cases"]} == {"MM-1": "link", "MM-2": "link", "MM-3": "reference"}

    s = await statuses(client)
    run = await make_run(client, pid)
    rcs = {c["key"]: c for c in await run_cases(client, run["id"])}

    async def status_now():
        listed = (await client.get(f"{API}/projects/{pid}/requirements")).json()
        return listed[0]["status"]

    await add_result(client, rcs["MM-1"]["id"], s["passed"]["id"])
    assert await status_now() == "in_progress"
    await add_result(client, rcs["MM-2"]["id"], s["passed"]["id"])
    await add_result(client, rcs["MM-3"]["id"], s["passed"]["id"])
    assert await status_now() == "passed"
    await add_result(client, rcs["MM-2"]["id"], s["blocked"]["id"])
    assert await status_now() == "blocked"
    await add_result(client, rcs["MM-3"]["id"], s["failed"]["id"])
    assert await status_now() == "failed"
    detail = (await client.get(f"{API}/requirements/{req['id']}")).json()
    trend = {c["key"]: c["trend"] for c in detail["cases"]}
    assert trend["MM-3"] == [s["passed"]["id"], s["failed"]["id"]]

    # A deleted run's results no longer count; a deleted case drops out.
    assert (await client.delete(f"{API}/runs/{run['id']}")).status_code == 204
    assert await status_now() == "not_tested"
    assert (await client.delete(f"{API}/cases/{cases[2]['id']}")).status_code == 204
    assert (await client.get(f"{API}/requirements/{req['id']}")).json()["case_count"] == 2

    # Unlinking keeps nothing behind.
    r = await client.put(f"{API}/requirements/{req['id']}/cases", json={"case_ids": []})
    assert r.json()["cases"] == []


async def test_reference_by_key_and_external_id_rules(client, proj):  # noqa: F811
    pid = proj["pid"]
    a = await make_requirement(client, pid, "Invoices are emailed", external_id="BILL-1")
    assert a["key"] == "MM-Q1"
    r = await client.post(f"{API}/projects/{pid}/requirements", json={"name": "Dup", "external_id": "bill-1"})
    assert r.status_code == 409
    b = await make_requirement(client, pid, "Tasks have due dates")
    r = await client.patch(f"{API}/requirements/{b['id']}", json={"external_id": "BILL-1"})
    assert r.status_code == 409
    # The case form's References link by requirement key too.
    case = await make_case(client, pid, proj["sched"]["id"], "Due date shows", references=["mm-q2, nothing-here"])
    assert case["references"] == ["mm-q2", "nothing-here"]
    assert [x["key"] for x in case["requirements"]] == ["MM-Q2"]
    assert (await client.get(f"{API}/requirements/{b['id']}")).json()["case_count"] == 1
    # Deleted requirements free their External ID and stop matching.
    assert (await client.delete(f"{API}/requirements/{a['id']}")).status_code == 204
    c = await make_requirement(client, pid, "Invoices v2", external_id="BILL-1")
    assert c["external_id"] == "BILL-1"
    # Cases from another project can't be linked.
    r = await client.post(f"{API}/projects", json={"name": "Other", "key": "OT"})
    other = r.json()
    from tests.test_repository import make_section, make_suite

    suite = await make_suite(client, other["id"])
    section = await make_section(client, suite["id"])
    foreign = await make_case(client, other["id"], section["id"])
    r = await client.put(f"{API}/requirements/{c['id']}/cases", json={"case_ids": [foreign["id"]]})
    assert r.status_code == 422


async def test_requirement_search_tags_and_permissions(client, proj, make_client):  # noqa: F811
    pid = proj["pid"]
    await make_requirement(client, pid, "Login with SSO", tags=["Auth", "Enterprise"], description="<p>SAML and OIDC</p>")
    await make_requirement(client, pid, "Password reset", tags=["auth"])
    await make_requirement(client, pid, "Invoice PDF", tags=["Billing"], external_id="BILL-9")
    url = f"{API}/projects/{pid}/requirements"

    def names(r):
        return [x["name"] for x in r.json()]

    assert names(await client.get(url, params={"tag": ["AUTH"]})) == ["Password reset", "Login with SSO"]
    assert names(await client.get(url, params={"tag": ["auth", "enterprise"]})) == ["Login with SSO"]
    assert names(await client.get(url, params={"q": "oidc"})) == ["Login with SSO"]
    assert names(await client.get(url, params={"q": "bill-9"})) == ["Invoice PDF"]
    assert names(await client.get(url, params={"q": "MM-Q2"})) == ["Password reset"]

    # Testers don't see requirements (no Requirements › View), and cases don't list them.
    roles = await role_ids(client)
    tester = make_client()
    await add_user(client, tester, "Tia Tester", [(pid, roles["Tester"])])
    assert (await tester.get(url)).status_code == 403
    await client.patch(f"{API}/cases/{proj['cases'][0]['id']}", json={"version_no": 1, "references": ["MM-Q1"]})
    seen = (await tester.get(f"{API}/cases/{proj['cases'][0]['id']}")).json()
    assert seen["references"] == ["MM-Q1"] and seen["requirements"] == []
