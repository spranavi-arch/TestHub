"""Comments, replies and @mentions; notifications and notification emails."""

import os

import httpx

from app.core.jobs import run_pending_jobs
from tests.helpers import API, add_user, role_ids
from tests.test_runs import make_run, proj, run_cases  # noqa: F401 - fixture

__all__ = ["proj"]
MAILPIT = os.environ.get("MAILPIT_API_URL", "http://mailpit:8025")


def mention(user: dict) -> str:
    u = user["user"]
    return f'<span data-type="mention" data-id="{u["id"]}" data-label="{u["name"]}">@{u["name"]}</span>'


async def comment(client, owner_type, owner_id, body, parent_id=None, expect=201):
    r = await client.post(
        f"{API}/comments", json={"owner_type": owner_type, "owner_id": owner_id, "body": body, "parent_id": parent_id}
    )
    assert r.status_code == expect, r.text
    return r.json()


async def comments(client, owner_type, owner_id):
    r = await client.get(f"{API}/comments", params={"owner_type": owner_type, "owner_id": owner_id})
    assert r.status_code == 200, r.text
    return r.json()


async def inbox(client, **params):
    r = await client.get(f"{API}/me/notifications", params=params)
    assert r.status_code == 200, r.text
    return r.json()


async def test_comments_replies_edit_delete(client, proj, make_client):  # noqa: F811
    pid, case = proj["pid"], proj["cases"][0]
    roles = await role_ids(client)
    tester = make_client()
    await add_user(client, tester, "Tia Tester", [(pid, roles["Tester"])])

    first = await comment(client, "case", case["id"], "<p>Steps 3 and 4 look swapped</p><script>alert(1)</script>")
    assert "<script>" not in first["body"] and first["author_name"] == "Admin A"
    assert first["can_edit"] and first["can_delete"]
    reply = await comment(tester, "case", case["id"], "<p>Agreed</p>", parent_id=first["id"])
    assert reply["parent_id"] == first["id"]
    # One level of replies: answering a reply joins the thread.
    nested = await comment(client, "case", case["id"], "<p>Fixed</p>", parent_id=reply["id"])
    assert nested["parent_id"] == first["id"]
    await comment(client, "case", case["id"], "<p> </p>", expect=422)

    seen = await comments(tester, "case", case["id"])
    assert [c["body"] for c in seen] == [first["body"], "<p>Agreed</p>", "<p>Fixed</p>"]
    assert [c["can_edit"] for c in seen] == [False, True, False]

    # Only the author edits; the author or an admin deletes.
    assert (await tester.patch(f"{API}/comments/{first['id']}", json={"body": "<p>x</p>"})).status_code == 403
    assert (await tester.delete(f"{API}/comments/{first['id']}")).status_code == 403
    r = await client.patch(f"{API}/comments/{first['id']}", json={"body": "<p>Steps 3 and 4 are swapped</p>"})
    assert r.status_code == 200 and r.json()["edited_at"]
    assert (await client.delete(f"{API}/comments/{reply['id']}")).status_code == 204

    # A deleted first comment stays as a placeholder while its thread has replies.
    assert (await client.delete(f"{API}/comments/{first['id']}")).status_code == 204
    seen = await comments(client, "case", case["id"])
    assert [(c["deleted"], c["body"]) for c in seen] == [(True, ""), (False, "<p>Fixed</p>")]
    await client.delete(f"{API}/comments/{nested['id']}")
    assert await comments(client, "case", case["id"]) == []

    activity = (await client.get(f"{API}/projects/{pid}/activity", params={"entity_type": "test_case"})).json()
    assert {"comment.created", "comment.deleted"} <= {a["action"] for a in activity}


async def test_comment_access_follows_the_owner(client, proj, make_client):  # noqa: F811
    pid = proj["pid"]
    run = await make_run(client, pid)
    outsider = make_client()
    await add_user(client, outsider, "Out Sider")
    c = await comment(client, "run", run["id"], "<p>Kick-off notes</p>")
    r = await outsider.get(f"{API}/comments", params={"owner_type": "run", "owner_id": run["id"]})
    assert r.status_code == 404
    r = await outsider.post(f"{API}/comments", json={"owner_type": "run", "owner_id": run["id"], "body": "<p>hi</p>"})
    assert r.status_code == 404
    assert (await outsider.delete(f"{API}/comments/{c['id']}")).status_code == 404
    # Replying across owners is refused.
    issue = (await client.post(f"{API}/projects/{pid}/issues", json={"title": "Bug"})).json()
    await comment(client, "issue", issue["id"], "<p>x</p>", parent_id=c["id"], expect=422)
    # Deleted owners have no comments.
    await client.delete(f"{API}/runs/{run['id']}")
    r = await client.get(f"{API}/comments", params={"owner_type": "run", "owner_id": run["id"]})
    assert r.status_code == 404


async def test_mentions_notify_members_only(client, proj, make_client):  # noqa: F811
    pid, case = proj["pid"], proj["cases"][0]
    roles = await role_ids(client)
    tester = make_client()
    tia = await add_user(client, tester, "Tia Tester", [(pid, roles["Tester"])])
    outsider = make_client()
    out = await add_user(client, outsider, "Out Sider")

    body = f"<p>{mention(tia)} and {mention(out)} please check</p>"
    c = await comment(client, "case", case["id"], body)
    assert 'data-type="mention"' in c["body"]

    got = await inbox(tester)
    assert got["unread"] == 1
    n = got["items"][0]
    assert n["kind"] == "mention" and n["actor_name"] == "Admin A" and not n["read"]
    assert n["title"] == "Admin A mentioned you on MM-1 Create a task"
    assert "please check" in n["text"] and n["path"] == f"/projects/{pid}/cases?case={case['id']}"
    assert (await inbox(outsider))["unread"] == 0  # not a project member
    assert (await inbox(client))["unread"] == 0  # never yourself

    # Editing doesn't notify again; a newly added mention does.
    await client.patch(f"{API}/comments/{c['id']}", json={"body": body + "<p>thanks</p>"})
    assert (await inbox(tester))["unread"] == 1

    # The email goes out through the worker.
    await run_pending_jobs()
    async with httpx.AsyncClient(base_url=MAILPIT) as mail:
        found = (await mail.get("/api/v1/search", params={"query": f'to:"{tia["user"]["email"]}" subject:"mentioned you"'})).json()
    assert found["messages_count"] == 1

    # Mark read.
    r = await tester.post(f"{API}/me/notifications/read", json={"ids": [n["id"]]})
    assert r.json() == {"marked": 1}
    assert (await inbox(tester))["unread"] == 0
    assert (await tester.post(f"{API}/me/notifications/read", json={})).status_code == 422


async def test_mentions_in_result_comments_notify(client, proj, make_client):  # noqa: F811
    """5C: @mentions work in result comments too, from the web app or the extension."""
    pid = proj["pid"]
    roles = await role_ids(client)
    tester, dev = make_client(), make_client()
    tia = await add_user(client, tester, "Tia Tester", [(pid, roles["Tester"])])
    lee = await add_user(client, dev, "Lee Lead", [(pid, roles["Lead"])])
    run = await make_run(client, pid)
    items = await run_cases(client, run["id"])
    s = {x["system_key"]: x["id"] for x in (await client.get(f"{API}/result-statuses")).json()}

    # One result: a link to that case in the run.
    await client.post(f"{API}/runs/{run['id']}/assign", json={"run_case_ids": [items[0]["id"]], "assignee_id": tia["user"]["id"]})
    r = await tester.post(f"{API}/run-cases/{items[0]['id']}/results",
                          json={"status_id": s["failed"], "comment": f"<p>{mention(lee)} the save button is broken</p>"})
    assert r.status_code == 201, r.text
    got = await inbox(dev)
    assert got["unread"] == 1
    n = got["items"][0]
    assert n["kind"] == "mention" and n["actor_name"] == "Tia Tester"
    assert n["title"] == f"Tia Tester mentioned you on MM-1 Create a task in MM-R{run['number']} {run['name']}"
    assert "save button is broken" in n["text"]
    assert n["path"] == f"/projects/{pid}/runs/{run['id']}?case={items[0]['id']}"
    result = r.json()["results"][0]
    assert 'data-type="mention"' in result["comment"]

    # Editing keeps the mention without notifying again; adding one notifies the new person.
    await tester.patch(f"{API}/results/{result['id']}", json={"comment": f"<p>{mention(lee)} {mention(tia)} still broken</p>"})
    assert (await inbox(dev))["unread"] == 1
    assert (await inbox(tester))["unread"] == 1  # the assignment only: never yourself

    # Several results at once: one notification, linking to the run.
    r = await client.post(f"{API}/runs/{run['id']}/results/bulk", json={
        "run_case_ids": [items[1]["id"], items[2]["id"]], "status_id": s["blocked"], "comment": f"<p>{mention(lee)} blocked</p>"})
    assert r.status_code == 200, r.text
    got = await inbox(dev)
    assert got["unread"] == 2 and got["items"][0]["title"].startswith("Admin A mentioned you on 2 results in MM-R")
    assert got["items"][0]["path"] == f"/projects/{pid}/runs/{run['id']}"

    await run_pending_jobs()
    async with httpx.AsyncClient(base_url=MAILPIT) as mail:
        found = (await mail.get("/api/v1/search", params={"query": f'to:"{lee["user"]["email"]}" subject:"mentioned you"'})).json()
    assert found["messages_count"] == 2


async def test_assignment_notifications_and_email_preferences(client, proj, make_client):  # noqa: F811
    pid = proj["pid"]
    roles = await role_ids(client)
    tester = make_client()
    tia = await add_user(client, tester, "Tia Tester", [(pid, roles["Tester"])])
    tid = tia["user"]["id"]

    prefs = (await tester.get(f"{API}/me/notification-preferences")).json()
    assert {p["kind"]: p["email"] for p in prefs} == {"mention": True, "run_assigned": True, "issue_assigned": True}
    r = await tester.put(f"{API}/me/notification-preferences", json={"email": {"run_assigned": False}})
    assert {p["kind"]: p["email"] for p in r.json()}["run_assigned"] is False
    assert (await tester.put(f"{API}/me/notification-preferences", json={"email": {"spam": True}})).status_code == 422

    # Run created with an assignee: one notification for all its cases.
    run = await make_run(client, pid, assignee_id=tid)
    got = await inbox(tester)
    assert got["unread"] == 1 and got["items"][0]["kind"] == "run_assigned"
    assert got["items"][0]["title"] == "Admin A assigned you 3 test cases in MM-R1 Regression"

    # Re-assigning cases already assigned to them doesn't notify again.
    rcs = await run_cases(client, run["id"])
    await client.post(f"{API}/runs/{run['id']}/assign", json={"run_case_ids": [rc["id"] for rc in rcs], "assignee_id": tid})
    assert (await inbox(tester))["unread"] == 1
    await client.post(f"{API}/runs/{run['id']}/assign", json={"run_case_ids": [rcs[0]["id"]], "assignee_id": None})
    await client.post(f"{API}/runs/{run['id']}/assign", json={"run_case_ids": [rcs[0]["id"]], "assignee_id": tid})
    got = await inbox(tester)
    assert got["unread"] == 2 and got["items"][0]["title"].startswith("Admin A assigned you 1 test case in")

    # Issues: on create and when the assignee changes.
    issue = (await client.post(f"{API}/projects/{pid}/issues", json={"title": "Bug", "assignee_id": tid})).json()
    assert (await inbox(tester))["items"][0]["kind"] == "issue_assigned"
    await client.patch(f"{API}/issues/{issue['id']}", json={"priority": "high"})
    assert (await inbox(tester))["unread"] == 3

    # Emails: run_assigned is off for Tia, issue_assigned is on.
    jobs_before = await run_pending_jobs()
    assert jobs_before >= 1
    async with httpx.AsyncClient(base_url=MAILPIT) as mail:
        found = (await mail.get("/api/v1/search", params={"query": f'to:"{tia["user"]["email"]}"'})).json()
    subjects = [m["Subject"] for m in found["messages"]]
    assert any("assigned you MM-I1" in s for s in subjects)
    assert not any("test case" in s for s in subjects)

    r = await tester.post(f"{API}/me/notifications/read", json={"all": True})
    assert r.json() == {"marked": 3}
    assert (await inbox(tester, unread_only=True))["items"] == []


async def test_comment_permissions_per_owner_type(client, proj, make_client):  # noqa: F811
    """Reading and writing comments needs View on the item: Testers can't see requirements."""
    pid = proj["pid"]
    roles = await role_ids(client)
    tester = make_client()
    await add_user(client, tester, "Tia Tester", [(pid, roles["Tester"])])
    run = await make_run(client, pid)
    issue = (await client.post(f"{API}/projects/{pid}/issues", json={"title": "Bug"})).json()
    req = (await client.post(f"{API}/projects/{pid}/requirements", json={"name": "Login"})).json()
    owners = {"case": proj["cases"][0]["id"], "run": run["id"], "issue": issue["id"], "requirement": req["id"]}
    for owner_type, owner_id in owners.items():
        expect = 403 if owner_type == "requirement" else 201
        await comment(tester, owner_type, owner_id, "<p>hello</p>", expect=expect)
        r = await tester.get(f"{API}/comments", params={"owner_type": owner_type, "owner_id": owner_id})
        assert r.status_code == (403 if owner_type == "requirement" else 200)
    await comment(client, "requirement", req["id"], "<p>admin can</p>")


async def test_notification_summary_tracks_the_list(client, proj, make_client):  # noqa: F811
    """The bell polls this summary and only fetches the list when it changes."""
    pid, case = proj["pid"], proj["cases"][0]
    roles = await role_ids(client)
    tester = make_client()
    tia = await add_user(client, tester, "Tia Tester", [(pid, roles["Tester"])])

    async def summary():
        r = await tester.get(f"{API}/me/notifications/summary")
        assert r.status_code == 200, r.text
        return r.json()

    assert await summary() == {"unread": 0, "latest_at": None}
    await comment(client, "case", case["id"], f"<p>{mention(tia)} one</p>")
    first = await summary()
    got = await inbox(tester)
    assert first["unread"] == 1 and first["latest_at"] == got["items"][0]["created_at"]
    await comment(client, "case", case["id"], f"<p>{mention(tia)} two</p>")
    second = await summary()
    assert second["unread"] == 2 and second["latest_at"] > first["latest_at"]
    await tester.post(f"{API}/me/notifications/read", json={"all": True})
    assert (await summary())["unread"] == 0
    assert (await client.get(f"{API}/me/notifications/summary")).json()["unread"] == 0  # only your own
