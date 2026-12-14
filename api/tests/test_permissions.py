"""Generated permission matrix: every project route x every kind of user.

Expected outcomes are derived from the seeded role definitions, not hand-written:
admin -> allowed everywhere, member -> allowed iff their role has the permission,
same-org non-member -> 404.
"""

import pytest

from app.core.permissions import SEED_ROLES
from tests.helpers import API, add_user, create_project, role_ids, signup

# (method, path template, permission, json body or None, success status)
ROUTES = [
    ("GET", "/projects/{pid}", "project.view", None, 200),
    ("PATCH", "/projects/{pid}", "project.edit", {"description": "changed"}, 200),
    ("DELETE", "/projects/{pid}", "project.delete", None, 204),
    ("GET", "/projects/{pid}/members", "project.view", None, 200),
    ("PUT", "/projects/{pid}/members", "project.edit", "CURRENT_MEMBERS", 200),
    ("GET", "/projects/{pid}/activity", "project.view", None, 200),
    ("GET", "/projects/{pid}/plans", "test_run.view", None, 200),
    ("POST", "/projects/{pid}/plans", "test_run.edit", {"name": "Release 2.4"}, 201),
    ("GET", "/projects/{pid}/issues", "issue.view", None, 200),
    ("POST", "/projects/{pid}/issues", "issue.edit", {"title": "Save button does nothing"}, 201),
    ("GET", "/projects/{pid}/requirements", "requirement.view", None, 200),
    ("POST", "/projects/{pid}/requirements", "requirement.edit", {"name": "Users can log in"}, 201),
    ("GET", "/projects/{pid}/dashboard", "dashboard.view", None, 200),
    ("GET", "/projects/{pid}/dashboard/matrix", "dashboard.view", None, 200),
]
ACTORS = ["admin", "Lead", "Tester", "outsider"]


def expected_status(actor: str, permission: str, success: int) -> int:
    if actor == "admin":
        return success
    if actor == "outsider":
        return 404
    return success if permission in SEED_ROLES[actor] else 403


@pytest.fixture
async def world(make_client):
    admin = make_client()
    await signup(admin)
    project = await create_project(admin, key="MTX", name="Matrix")
    roles = await role_ids(admin)
    clients = {"admin": admin}
    for actor in ("Lead", "Tester"):
        clients[actor] = make_client()
        await add_user(admin, clients[actor], f"{actor} User", [(project["id"], roles[actor])])
    clients["outsider"] = make_client()
    await add_user(admin, clients["outsider"], "Out Sider")
    return clients, project


@pytest.mark.parametrize("actor", ACTORS)
@pytest.mark.parametrize("method,path,permission,body,success", ROUTES, ids=[f"{r[0]} {r[1]}" for r in ROUTES])
async def test_project_route_matrix(world, actor, method, path, permission, body, success):
    clients, project = world
    url = API + path.format(pid=project["id"])
    if body == "CURRENT_MEMBERS":
        current = (await clients["admin"].get(f"{API}/projects/{project['id']}/members")).json()
        body = {"members": [{"user_id": m["user_id"], "role_id": m["role_id"]} for m in current]}
    r = await clients[actor].request(method, url, json=body)
    assert r.status_code == expected_status(actor, permission, success), r.text


@pytest.mark.parametrize("actor,expected", [("admin", 201), ("Lead", 403), ("Tester", 403), ("outsider", 403)])
async def test_only_admins_create_projects(world, actor, expected):
    clients, _ = world
    r = await clients[actor].post(f"{API}/projects", json={"name": "New", "key": "NEW"})
    assert r.status_code == expected


@pytest.mark.parametrize("actor", ["Lead", "Tester", "outsider"])
async def test_admin_routes_need_admin(world, actor):
    clients, _ = world
    c = clients[actor]
    assert (await c.get(f"{API}/admin/users")).status_code == 403
    assert (await c.get(f"{API}/admin/invites")).status_code == 403
    assert (await c.post(f"{API}/admin/roles", json={"name": "X", "permissions": []})).status_code == 403


async def test_members_see_only_their_projects(world, make_client):
    clients, project = world
    await create_project(clients["admin"], key="HID", name="Hidden")
    tester_projects = (await clients["Tester"].get(f"{API}/projects")).json()
    assert [p["id"] for p in tester_projects] == [project["id"]]
    assert tester_projects[0]["my_permissions"] == SEED_ROLES["Tester"]
    assert (await clients["outsider"].get(f"{API}/projects")).json() == []
    me = (await clients["Tester"].get(f"{API}/me")).json()
    assert [p["id"] for p in me["projects"]] == [project["id"]]


async def test_role_permission_change_applies_immediately(world):
    clients, project = world
    roles = await role_ids(clients["admin"])
    url = f"{API}/projects/{project['id']}"
    assert (await clients["Tester"].patch(url, json={"description": "x"})).status_code == 403
    r = await clients["admin"].patch(
        f"{API}/admin/roles/{roles['Tester']}", json={"permissions": [*SEED_ROLES["Tester"], "project.edit"]}
    )
    assert r.status_code == 200
    assert (await clients["Tester"].patch(url, json={"description": "x"})).status_code == 200


async def test_role_rules(world):
    clients, _ = world
    admin = clients["admin"]
    roles = await role_ids(admin)
    assert (await admin.delete(f"{API}/admin/roles/{roles['Tester']}")).status_code == 400  # built-in
    bad = await admin.post(f"{API}/admin/roles", json={"name": "Odd", "permissions": ["project.fly"]})
    assert bad.status_code == 422
    dup = await admin.post(f"{API}/admin/roles", json={"name": "lead", "permissions": []})
    assert dup.status_code == 409
    created = await admin.post(f"{API}/admin/roles", json={"name": "Viewer", "permissions": ["project.view"]})
    assert created.status_code == 201
    assert (await admin.delete(f"{API}/admin/roles/{created.json()['id']}")).status_code == 204


async def test_edit_or_delete_implies_view(world):
    admin = world[0]["admin"]
    r = await admin.post(f"{API}/admin/roles", json={"name": "Runner", "permissions": ["test_run.edit", "issue.delete"]})
    assert r.status_code == 201
    assert set(r.json()["permissions"]) == {"test_run.view", "test_run.edit", "issue.view", "issue.delete"}
    # Reports are view-only: the retired report.edit/delete are dropped, and Reports › View brings Dashboard › View.
    r = await admin.post(f"{API}/admin/roles", json={"name": "Reporter", "permissions": ["report.view", "report.delete"]})
    assert r.status_code == 201
    assert set(r.json()["permissions"]) == {"report.view", "dashboard.view"}
