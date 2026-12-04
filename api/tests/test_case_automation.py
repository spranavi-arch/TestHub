"""Test cases: Automated (yes/no) and User story. Not versioned, filterable, bulk-editable, in CSV."""

from tests.helpers import API
from tests.test_import_export import do_import, files, read_export
from tests.test_runs import proj  # noqa: F401 - fixture

__all__ = ["proj"]


async def test_create_update_and_filter(client, proj):  # noqa: F811
    pid, sched = proj["pid"], proj["sched"]
    r = await client.post(f"{API}/projects/{pid}/cases", json={
        "section_id": sched["id"], "title": "Archive a task", "is_automated": True, "user_story": "  JIRA-42 ",
    })
    assert r.status_code == 201, r.text
    case = r.json()
    assert case["is_automated"] is True and case["user_story"] == "JIRA-42" and case["version_no"] == 1

    # Defaults on existing cases.
    first = (await client.get(f"{API}/cases/{proj['cases'][0]['id']}")).json()
    assert first["is_automated"] is False and first["user_story"] is None

    # Changing them doesn't make a new version, and is in the activity log.
    r = await client.patch(f"{API}/cases/{case['id']}", json={
        "version_no": 1, "is_automated": False, "user_story": "https://jira.example.com/browse/JIRA-43",
    })
    assert r.status_code == 200, r.text
    assert r.json()["version_no"] == 1 and r.json()["is_automated"] is False
    assert r.json()["user_story"].endswith("JIRA-43")
    r = await client.patch(f"{API}/cases/{case['id']}", json={"version_no": 1, "user_story": ""})
    assert r.json()["user_story"] is None
    acts = (await client.get(f"{API}/projects/{pid}/activity")).json()
    assert any(a["action"] == "case.updated" and "is_automated" in a["diff"].get("fields", []) for a in acts)

    # Leaving them out of an edit keeps them.
    await client.patch(f"{API}/cases/{case['id']}", json={"version_no": 1, "is_automated": True, "user_story": "JIRA-9"})
    r = await client.patch(f"{API}/cases/{case['id']}", json={"version_no": 1, "title": "Archive a task (v2)"})
    assert r.json()["version_no"] == 2 and r.json()["is_automated"] is True and r.json()["user_story"] == "JIRA-9"

    listed = (await client.get(f"{API}/projects/{pid}/cases", params={"automated": "true"})).json()
    assert [c["title"] for c in listed["items"]] == ["Archive a task (v2)"] and listed["items"][0]["is_automated"]
    manual = (await client.get(f"{API}/projects/{pid}/cases", params={"automated": "false"})).json()
    assert manual["total"] == 3
    found = (await client.get(f"{API}/projects/{pid}/cases", params={"q": "jira-9"})).json()
    assert [c["key"] for c in found["items"]] == ["MM-4"]
    assert (await client.post(f"{API}/projects/{pid}/cases", json={
        "section_id": sched["id"], "title": "x", "user_story": "y" * 1001,
    })).status_code == 422


async def test_bulk_set_automated(client, proj):  # noqa: F811
    pid = proj["pid"]
    ids = [c["id"] for c in proj["cases"][:2]]
    r = await client.post(f"{API}/projects/{pid}/cases/bulk", json={"ids": ids, "action": "update", "is_automated": True})
    assert r.status_code == 200 and r.json()["count"] == 2
    for cid in ids:
        c = (await client.get(f"{API}/cases/{cid}")).json()
        assert c["is_automated"] is True and c["version_no"] == 1
    r = await client.post(f"{API}/projects/{pid}/cases/bulk", json={"ids": ids, "action": "update"})
    assert r.status_code == 422


async def test_csv_round_trip(client, proj):  # noqa: F811
    pid = proj["pid"]
    cid = proj["cases"][0]["id"]
    await client.patch(f"{API}/cases/{cid}", json={"version_no": 1, "is_automated": True, "user_story": "JIRA-1"})
    r = await client.get(f"{API}/projects/{pid}/cases/export.csv")
    rows = read_export(r.text)
    assert (rows[0]["Automated"], rows[0]["User story"]) == ("Yes", "JIRA-1")
    assert (rows[1]["Automated"], rows[1]["User story"]) == ("No", "")
    only = read_export((await client.get(f"{API}/projects/{pid}/cases/export.csv", params={"automated": "true"})).text)
    assert [x["Title"] for x in only] == ["Create a task"]

    preview = (await client.post(f"{API}/projects/{pid}/cases/import/preview", files=files(r.text[1:]))).json()
    assert preview["mapping"]["automated"] == 13 and preview["mapping"]["user_story"] == 14

    text = "Title,Automated,Story\nA,yes,JIRA-7\nB,no,\nC,maybe,\n"
    mapping = {"title": 0, "automated": 1, "user_story": 2}
    r = await do_import(client, pid, text, mapping)
    assert r.status_code == 422 and 'Automated "maybe"' in r.json()["errors"][0]["message"]
    r = await do_import(client, pid, text.replace("maybe", "Automated"), mapping)
    assert r.status_code == 200, r.text
    imported = {c["title"]: c for c in (await client.get(f"{API}/projects/{pid}/cases", params={"q": ""})).json()["items"]}
    assert imported["A"]["is_automated"] and imported["A"]["user_story"] == "JIRA-7"
    assert not imported["B"]["is_automated"] and imported["B"]["user_story"] is None
    assert imported["C"]["is_automated"]
