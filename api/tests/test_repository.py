"""Suites, sections, test cases and their immutable versions."""

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.config import get_settings
from tests.helpers import API, add_user, create_project, role_ids, signup


async def make_suite(client, project_id, name="Tasks"):
    r = await client.post(f"{API}/projects/{project_id}/suites", json={"name": name})
    assert r.status_code == 201, r.text
    return r.json()


async def make_section(client, suite_id, name="Scheduling"):
    r = await client.post(f"{API}/suites/{suite_id}/sections", json={"name": name})
    assert r.status_code == 201, r.text
    return r.json()


async def make_case(client, project_id, section_id, title="Create a task", **extra):
    body = {"section_id": section_id, "title": title} | extra
    r = await client.post(f"{API}/projects/{project_id}/cases", json=body)
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture
async def repo(client):
    me = await signup(client)
    project = await create_project(client, key="MM", name="Matter Manager")
    suite = await make_suite(client, project["id"])
    section = await make_section(client, suite["id"])
    return {"me": me, "project": project, "suite": suite, "section": section}


async def test_new_org_has_default_types_and_statuses(client, repo):
    types = (await client.get(f"{API}/case-types")).json()
    assert [t["name"] for t in types] == ["Functional", "Regression", "Smoke", "Acceptance", "Other"]


async def test_tree_counts_and_reorder(client, repo):
    pid = repo["project"]["id"]
    second = await make_suite(client, pid, "Import")
    other_section = await make_section(client, repo["suite"]["id"], "Export")
    await make_case(client, pid, repo["section"]["id"])
    await make_case(client, pid, other_section["id"], "Export to CSV")

    tree = (await client.get(f"{API}/projects/{pid}/suites")).json()
    assert [s["name"] for s in tree] == ["Tasks", "Import"]
    assert tree[0]["case_count"] == 2
    assert [s["name"] for s in tree[0]["sections"]] == ["Scheduling", "Export"]

    r = await client.post(f"{API}/projects/{pid}/suites/reorder", json={"ids": [second["id"], repo["suite"]["id"]]})
    assert r.status_code == 204
    tree = (await client.get(f"{API}/projects/{pid}/suites")).json()
    assert [s["name"] for s in tree] == ["Import", "Tasks"]

    # A reorder must list every item exactly once.
    r = await client.post(f"{API}/projects/{pid}/suites/reorder", json={"ids": [second["id"]]})
    assert r.status_code == 422


async def test_case_gets_key_and_version_one(client, repo):
    case = await make_case(
        client, repo["project"]["id"], repo["section"]["id"],
        priority="high", estimate_minutes=15,
        steps=[{"instruction": "<p>Open Tasks</p>", "expected": "<p>List shows</p>"}, {"instruction": "", "expected": ""}],
    )
    assert case["key"] == "MM-1"
    assert case["version_no"] == 1
    assert case["priority"] == "high"
    assert len(case["steps"]) == 1  # the empty row is dropped
    second = await make_case(client, repo["project"]["id"], repo["section"]["id"], "Delete a task")
    assert second["key"] == "MM-2"


async def test_every_save_is_a_new_version_and_old_ones_stay(client, repo):
    case = await make_case(client, repo["project"]["id"], repo["section"]["id"], steps=[{"instruction": "<p>Old step</p>"}])
    url = f"{API}/cases/{case['id']}"

    r = await client.patch(url, json={"version_no": 1, "title": "Create a task quickly", "steps": [{"instruction": "<p>New step</p>"}]})
    assert r.status_code == 200, r.text
    assert r.json()["version_no"] == 2

    # Saving without changes doesn't add a version.
    r = await client.patch(url, json={"version_no": 2, "title": "Create a task quickly"})
    assert r.json()["version_no"] == 2

    versions = (await client.get(f"{url}/versions")).json()
    assert [v["version_no"] for v in versions] == [2, 1]
    v1 = (await client.get(f"{url}/versions/1")).json()
    assert v1["title"] == "Create a task"
    assert v1["steps"][0]["instruction"] == "<p>Old step</p>"


async def test_stale_save_is_refused(client, repo):
    case = await make_case(client, repo["project"]["id"], repo["section"]["id"])
    url = f"{API}/cases/{case['id']}"
    assert (await client.patch(url, json={"version_no": 1, "title": "First editor"})).status_code == 200
    r = await client.patch(url, json={"version_no": 1, "title": "Second editor"})
    assert r.status_code == 409
    assert (await client.get(url)).json()["title"] == "First editor"


async def test_rich_text_is_cleaned(client, repo):
    own_image = f"/api/v1/attachments/{uuid.uuid4()}/raw"
    case = await make_case(
        client, repo["project"]["id"], repo["section"]["id"],
        preconditions=(
            '<p onclick="x()">Logged in<script>alert(1)</script></p>'
            f'<img src="https://tracker.example/pixel.gif"><img src="{own_image}">'
            '<a href="javascript:alert(1)">bad</a><a href="https://ok.example">ok</a>'
        ),
    )
    html = case["preconditions"]
    assert "script" not in html and "onclick" not in html and "javascript" not in html
    assert "tracker.example" not in html
    assert own_image in html
    assert 'href="https://ok.example"' in html


async def test_move_bulk_and_search(client, repo):
    pid = repo["project"]["id"]
    target = await make_section(client, repo["suite"]["id"], "Archive")
    a = await make_case(client, pid, repo["section"]["id"], "Alpha")
    b = await make_case(client, pid, repo["section"]["id"], "Beta")

    r = await client.post(f"{API}/projects/{pid}/cases/bulk", json={"ids": [a["id"], b["id"]], "action": "move", "section_id": target["id"]})
    assert r.json() == {"count": 2}
    listed = (await client.get(f"{API}/projects/{pid}/cases", params={"section_id": target["id"]})).json()
    assert [c["title"] for c in listed["items"]] == ["Alpha", "Beta"]

    r = await client.post(f"{API}/projects/{pid}/cases/bulk", json={"ids": [a["id"]], "action": "update", "priority": "critical"})
    assert r.status_code == 200
    updated = (await client.get(f"{API}/cases/{a['id']}")).json()
    assert updated["priority"] == "critical" and updated["version_no"] == 2

    by_key = (await client.get(f"{API}/projects/{pid}/cases", params={"q": "MM-2"})).json()
    assert [c["title"] for c in by_key["items"]] == ["Beta"]
    by_title = (await client.get(f"{API}/projects/{pid}/cases", params={"q": "alp"})).json()
    assert [c["title"] for c in by_title["items"]] == ["Alpha"]

    r = await client.post(f"{API}/projects/{pid}/cases/bulk", json={"ids": [a["id"], b["id"]], "action": "delete"})
    assert r.json() == {"count": 2}
    assert (await client.get(f"{API}/projects/{pid}/cases")).json()["total"] == 0


async def test_reorder_cases_in_section(client, repo):
    pid, sid = repo["project"]["id"], repo["section"]["id"]
    a = await make_case(client, pid, sid, "Alpha")
    b = await make_case(client, pid, sid, "Beta")
    r = await client.post(f"{API}/sections/{sid}/cases/reorder", json={"ids": [b["id"], a["id"]]})
    assert r.status_code == 204
    items = (await client.get(f"{API}/projects/{pid}/cases")).json()["items"]
    assert [c["title"] for c in items] == ["Beta", "Alpha"]


async def test_deleting_a_section_soft_deletes_its_cases(client, repo, owner_engine):
    pid = repo["project"]["id"]
    case = await make_case(client, pid, repo["section"]["id"])
    assert (await client.delete(f"{API}/sections/{repo['section']['id']}")).status_code == 204

    assert (await client.get(f"{API}/projects/{pid}/cases")).json()["total"] == 0
    assert (await client.get(f"{API}/cases/{case['id']}")).status_code == 404
    async with owner_engine.connect() as conn:
        row = (await conn.execute(
            text("SELECT c.deleted_batch = s.deleted_batch FROM test_cases c JOIN sections s ON s.id = c.section_id WHERE c.id = :id"),
            {"id": case["id"]},
        )).scalar_one()
    assert row is True  # same batch, so a later restore brings both back together


async def test_versions_cannot_be_changed_in_the_database(client, repo):
    case = await make_case(client, repo["project"]["id"], repo["section"]["id"])
    engine = create_async_engine(get_settings().database_url_app, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT set_config('app.org_id', :o, true)"), {"o": repo["me"]["org"]["id"]})
            with pytest.raises(DBAPIError, match="permission denied"):
                await conn.execute(text("UPDATE test_case_versions SET title = 'rewritten' WHERE case_id = :id"), {"id": case["id"]})
    finally:
        await engine.dispose()


async def test_other_org_cannot_see_cases(make_client, client, repo):
    case = await make_case(client, repo["project"]["id"], repo["section"]["id"])
    other = make_client()
    await signup(other, org="Org B")
    assert (await other.get(f"{API}/cases/{case['id']}")).status_code == 404
    assert (await other.patch(f"{API}/cases/{case['id']}", json={"version_no": 1, "title": "x"})).status_code == 404
    assert (await other.delete(f"{API}/suites/{repo['suite']['id']}")).status_code == 404


async def test_case_image_upload_and_raw_redirect(client, repo):
    pid = repo["project"]["id"]
    r = await client.post(f"{API}/attachments", json={"owner_type": "case_image", "owner_id": pid, "filename": "shot.png", "size": 10, "mime": "image/png"})
    assert r.status_code == 201, r.text
    r = await client.get(f"{API}/attachments/{r.json()['id']}/raw", follow_redirects=False)
    assert r.status_code == 307
    assert "shot.png" in r.headers["location"]


async def test_external_and_automation_ids(client, repo):
    pid, sid = repo["project"]["id"], repo["section"]["id"]
    case = await make_case(client, pid, sid, external_id="  REQ-7 ", automation_id="tasks.spec.ts > creates a task")
    assert case["external_id"] == "REQ-7"
    assert case["automation_id"] == "tasks.spec.ts > creates a task"
    assert case["version_no"] == 1

    # Unique within the project, ignoring case.
    r = await client.post(f"{API}/projects/{pid}/cases", json={"section_id": sid, "title": "Dup", "external_id": "req-7"})
    assert r.status_code == 409 and "External ID" in r.json()["detail"]
    other = await make_case(client, pid, sid, "Other")
    r = await client.patch(f"{API}/cases/{other['id']}", json={"version_no": 1, "automation_id": "TASKS.spec.ts > creates a task"})
    assert r.status_code == 409 and "Automation ID" in r.json()["detail"]

    # Changing only an ID doesn't create a new version; blank clears it.
    r = await client.patch(f"{API}/cases/{case['id']}", json={"version_no": 1, "external_id": "REQ-8"})
    assert r.status_code == 200 and r.json()["external_id"] == "REQ-8" and r.json()["version_no"] == 1
    r = await client.patch(f"{API}/cases/{case['id']}", json={"version_no": 1, "external_id": ""})
    assert r.json()["external_id"] is None

    # Search finds a case by its Automation ID; a deleted case frees its IDs.
    found = (await client.get(f"{API}/projects/{pid}/cases", params={"q": "tasks.spec.ts > creates a task"})).json()
    assert [c["id"] for c in found["items"]] == [case["id"]]
    assert (await client.delete(f"{API}/cases/{case['id']}")).status_code == 204
    await make_case(client, pid, sid, "Reuse", automation_id="tasks.spec.ts > creates a task")

    # Another project may use the same ID.
    p2 = await create_project(client, key="P2", name="Second")
    s2 = await make_section(client, (await make_suite(client, p2["id"]))["id"])
    await make_case(client, p2["id"], s2["id"], automation_id="tasks.spec.ts > creates a task")


async def test_case_files_list_and_delete(client, repo):
    case = await make_case(client, repo["project"]["id"], repo["section"]["id"])
    body = {"owner_type": "case", "owner_id": case["id"], "filename": "data.csv", "size": 10, "mime": "text/csv"}
    r = await client.post(f"{API}/attachments", json=body)
    assert r.status_code == 201, r.text
    file_id = r.json()["id"]
    listed = (await client.get(f"{API}/attachments", params={"owner_type": "case", "owner_id": case["id"]})).json()
    assert [f["filename"] for f in listed] == ["data.csv"]
    assert (await client.delete(f"{API}/attachments/{file_id}")).status_code == 204
    assert (await client.get(f"{API}/attachments", params={"owner_type": "case", "owner_id": case["id"]})).json() == []
    assert (await client.get(f"{API}/attachments/{file_id}")).status_code == 404
    # The owner must be a real test case.
    r = await client.post(f"{API}/attachments", json=body | {"owner_id": str(uuid.uuid4())})
    assert r.status_code == 404


# ------------------------------------------------------------------ permissions
@pytest.fixture
async def team(make_client):
    admin = make_client()
    await signup(admin)
    project = await create_project(admin, key="PRM", name="Perms")
    roles = await role_ids(admin)
    suite = await make_suite(admin, project["id"])
    section = await make_section(admin, suite["id"])
    case = await make_case(admin, project["id"], section["id"])
    clients = {"admin": admin}
    for actor in ("Lead", "Tester"):
        clients[actor] = make_client()
        await add_user(admin, clients[actor], f"{actor} User", [(project["id"], roles[actor])])
    clients["outsider"] = make_client()
    await add_user(admin, clients["outsider"], "Out Sider")
    return clients, {"pid": project["id"], "suite": suite["id"], "section": section["id"], "case": case["id"]}


# (method, path, body, expected status per actor: admin, Lead, Tester, outsider)
REPO_ROUTES = [
    ("GET", "/projects/{pid}/suites", None, (200, 200, 200, 404)),
    ("GET", "/projects/{pid}/cases", None, (200, 200, 200, 404)),
    ("GET", "/cases/{case}", None, (200, 200, 200, 404)),
    ("GET", "/cases/{case}/versions", None, (200, 200, 200, 404)),
    ("POST", "/projects/{pid}/suites", {"name": "New"}, (201, 201, 403, 404)),
    ("POST", "/suites/{suite}/sections", {"name": "New"}, (201, 201, 403, 404)),
    ("PATCH", "/sections/{section}", {"name": "Renamed"}, (200, 200, 403, 404)),
    ("POST", "/projects/{pid}/cases", "NEW_CASE", (201, 201, 403, 404)),
    ("PATCH", "/cases/{case}", "EDIT_CASE", (200, 200, 403, 404)),
    ("GET", "/attachments?owner_type=case&owner_id={case}", None, (200, 200, 200, 404)),
    ("POST", "/attachments", "CASE_FILE", (201, 201, 403, 404)),
    ("DELETE", "/cases/{case}", None, (204, 403, 403, 404)),
    ("DELETE", "/sections/{section}", None, (204, 403, 403, 404)),
    ("DELETE", "/suites/{suite}", None, (204, 403, 403, 404)),
]
ACTORS = ["admin", "Lead", "Tester", "outsider"]


@pytest.mark.parametrize("actor_index,actor", list(enumerate(ACTORS)))
@pytest.mark.parametrize("method,path,body,expected", REPO_ROUTES, ids=[f"{r[0]} {r[1]}" for r in REPO_ROUTES])
async def test_repository_permission_matrix(team, actor_index, actor, method, path, body, expected):
    clients, ids = team
    if body == "NEW_CASE":
        body = {"section_id": ids["section"], "title": "Another"}
    elif body == "CASE_FILE":
        body = {"owner_type": "case", "owner_id": ids["case"], "filename": "log.txt", "size": 5, "mime": "text/plain"}
    elif body == "EDIT_CASE":
        body = {"version_no": 1, "title": "Edited"}
    r = await clients[actor].request(method, API + path.format(**ids), json=body)
    assert r.status_code == expected[actor_index], r.text
