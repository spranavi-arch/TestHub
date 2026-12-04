"""CSV export, the full import wizard (custom-field and ID columns, saved mappings) and large
imports run by the worker."""

import csv
import io
import json

import pytest

from app.core.csv_import import parse_custom_cell
from app.core.jobs import run_pending_jobs
from tests.helpers import API, add_user, create_project, role_ids, signup
from tests.test_repository import make_case, make_section, make_suite


def files(text: str, name: str = "cases.csv"):
    return {"file": (name, text.encode(), "text/csv")}


@pytest.fixture
async def proj(client):
    await signup(client)
    project = await create_project(client, key="IO", name="In Out")
    return project


async def make_field(client, **body):
    r = await client.post(f"{API}/admin/custom-fields", json={"entity": "case", "type": "text"} | body)
    assert r.status_code == 201, r.text
    return r.json()


async def do_import(client, pid, text, mapping):
    return await client.post(f"{API}/projects/{pid}/cases/import", files=files(text), data={"mapping": json.dumps(mapping)})


def read_export(body: str) -> list[dict]:
    assert body.startswith("﻿")
    return list(csv.DictReader(io.StringIO(body[1:])))


def test_parse_custom_cells():
    choices = {"choices": [{"id": "a1", "label": "Web"}, {"id": "b2", "label": "API"}]}
    assert parse_custom_cell("checkbox", {}, "Yes", {}) is True
    assert parse_custom_cell("checkbox", {}, "no", {}) is False
    assert parse_custom_cell("date", {}, "31/12/2026", {}) == "2026-12-31"
    assert parse_custom_cell("integer", {}, "1,200", {}) == 1200
    assert parse_custom_cell("dropdown", choices, "api", {}) == "b2"
    assert parse_custom_cell("multiselect", choices, "web; API", {}) == ["a1", "b2"]
    assert parse_custom_cell("user", {}, "Ann@Example.com", {"ann@example.com": "u1"}) == "u1"
    assert parse_custom_cell("steps", {}, "1. a\n2. b", {}) == [{"instruction": "<p>a</p>", "expected": ""}, {"instruction": "<p>b</p>", "expected": ""}]
    for t, raw in (("checkbox", "maybe"), ("date", "soon"), ("integer", "1.5"), ("dropdown", "Mobile"), ("user", "nobody")):
        with pytest.raises(ValueError):
            parse_custom_cell(t, choices, raw, {})


async def test_import_custom_and_id_columns(client, proj):
    pid = proj["id"]
    component = await make_field(client, type="dropdown", name="Component", options={"choices": ["Web", "API"]}, required=True)
    tags = await make_field(client, type="multiselect", name="Tags", options={"choices": ["smoke", "slow"]})
    text = (
        "Title,Component,Tags,External ID,Automation ID\n"
        "Log in,web,smoke,REQ-1,tests/login.spec.ts\n"
        "Log out,API,\"smoke, slow\",REQ-2,\n"
    )
    preview = (await client.post(f"{API}/projects/{pid}/cases/import/preview", files=files(text))).json()
    cf_component, cf_tags = f"cf:{component['id']}", f"cf:{tags['id']}"
    assert preview["mapping"] == {"title": 0, cf_component: 1, cf_tags: 2, "external_id": 3, "automation_id": 4}
    assert {f["key"] for f in preview["custom_fields"]} == {cf_component, cf_tags}
    assert preview["background"] is False

    r = await do_import(client, pid, text, preview["mapping"])
    assert r.status_code == 200, r.text
    cases = (await client.get(f"{API}/projects/{pid}/cases")).json()["items"]
    detail = (await client.get(f"{API}/cases/{cases[1]['id']}")).json()
    web, api = (c["id"] for c in component["options"]["choices"])
    assert detail["custom_values"] == {component["id"]: api, tags["id"]: [c["id"] for c in tags["options"]["choices"]]}
    assert detail["external_id"] == "REQ-2"


async def test_import_row_errors_for_custom_fields_and_ids(client, proj):
    pid = proj["id"]
    section = await make_section(client, (await make_suite(client, pid))["id"])
    await make_case(client, pid, section["id"], "Existing", external_id="REQ-9")
    component = await make_field(client, type="dropdown", name="Component", options={"choices": ["Web"]}, required=True)
    text = "Title,Component,External ID\nA,Mobile,\nB,,\nC,Web,REQ-9\nD,Web,R-1\nE,Web,r-1\n"
    r = await do_import(client, pid, text, {"title": 0, f"cf:{component['id']}": 1, "external_id": 2})
    assert r.status_code == 422
    assert r.json()["errors"] == [
        {"row": 2, "message": 'Component: "Mobile" is not one of the choices (Web)'},
        {"row": 3, "message": "Fill in the required field: Component"},
        {"row": 4, "message": 'External ID "req-9" is already used by a test case in this project'},
        {"row": 6, "message": 'External ID "r-1" is also used on row 5'},
    ]
    assert (await client.get(f"{API}/projects/{pid}/cases")).json()["total"] == 1


async def test_export_round_trip(client, proj):
    pid = proj["id"]
    component = await make_field(client, type="dropdown", name="Component", options={"choices": ["Web", "API"]})
    web = component["options"]["choices"][0]["id"]
    suite = await make_suite(client, pid, "Tasks")
    section = await make_section(client, suite["id"], "Scheduling")
    await make_case(
        client, pid, section["id"], "Create a task", priority="high", estimate_minutes=15, external_id="T-1",
        preconditions="<p>Signed in &amp; ready</p>",
        steps=[{"instruction": "<p>Open Tasks</p>", "expected": "<p>List shows</p>"}, {"instruction": "<p>Click New</p>", "expected": ""}],
        custom_values={component["id"]: web},
    )
    await make_case(client, pid, section["id"], "Delete a task", priority="low")

    r = await client.get(f"{API}/projects/{pid}/cases/export.csv")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    rows = read_export(r.text)
    assert rows[0]["ID"] == "IO-1"
    assert rows[0]["Preconditions"] == "Signed in & ready"
    assert rows[0]["Steps"] == "1. Open Tasks\n2. Click New"
    assert rows[0]["Expected"] == "1. List shows\n2."
    assert rows[0]["Component"] == "Web" and rows[0]["Priority"] == "High" and rows[0]["Estimate"] == "15"

    # Filters apply to the export, as on the list.
    only_high = read_export((await client.get(f"{API}/projects/{pid}/cases/export.csv", params={"priority": "high"})).text)
    assert [row["Title"] for row in only_high] == ["Create a task"]

    # Re-import into a second project: the guessed mapping reads every column back.
    other = await create_project(client, key="IO2", name="Second")
    preview = (await client.post(f"{API}/projects/{other['id']}/cases/import/preview", files=files(r.text[1:]))).json()
    assert preview["mapping"]["external_id"] == 10 and preview["mapping"][f"cf:{component['id']}"] == 15
    assert (await do_import(client, other["id"], r.text[1:], preview["mapping"])).status_code == 200
    copied = (await client.get(f"{API}/projects/{other['id']}/cases")).json()["items"]
    first = (await client.get(f"{API}/cases/{copied[0]['id']}")).json()
    assert first["title"] == "Create a task" and first["priority"] == "high" and first["estimate_minutes"] == 15
    assert [s["instruction"] for s in first["steps"]] == ["<p>Open Tasks</p>", "<p>Click New</p>"]
    assert [s["expected"] for s in first["steps"]] == ["<p>List shows</p>", ""]
    assert first["custom_values"] == {component["id"]: web} and first["external_id"] == "T-1"


async def test_saved_mappings(make_client, client, proj):
    pid = proj["id"]
    body = {"name": "Spreadsheet A", "mapping": {"title": "Case name", "steps": "Do this"}}
    r = await client.post(f"{API}/projects/{pid}/import-mappings", json=body)
    assert r.status_code == 201, r.text
    saved = r.json()
    r = await client.post(f"{API}/projects/{pid}/import-mappings", json={"name": "spreadsheet a", "mapping": {"title": "Name"}})
    assert r.status_code == 201 and r.json()["id"] == saved["id"]  # same name replaces
    assert (await client.post(f"{API}/projects/{pid}/import-mappings", json={"name": "X", "mapping": {"nope": "a"}})).status_code == 422
    listed = (await client.get(f"{API}/projects/{pid}/import-mappings")).json()
    assert listed == [saved | {"name": "Spreadsheet A", "mapping": {"title": "Name"}}]

    roles = await role_ids(client)
    tester = make_client()
    await add_user(client, tester, "Tess Tester", [(pid, roles["Tester"])])
    assert (await tester.get(f"{API}/projects/{pid}/import-mappings")).status_code == 403
    assert (await tester.delete(f"{API}/import-mappings/{saved['id']}")).status_code == 403
    assert (await client.delete(f"{API}/import-mappings/{saved['id']}")).status_code == 204
    assert (await client.get(f"{API}/projects/{pid}/import-mappings")).json() == []


async def test_large_import_runs_in_the_worker(client, proj):
    pid = proj["id"]
    text = "Title,Priority\n" + "".join(f"Case {i},High\n" for i in range(5001))
    r = await do_import(client, pid, text, {"title": 0, "priority": 1})
    assert r.status_code == 202, r.text
    job_id = r.json()["job_id"]
    job = (await client.get(f"{API}/jobs/{job_id}")).json()
    assert job["status"] == "queued" and job["kind"] == "cases.import"
    assert (await client.get(f"{API}/projects/{pid}/cases")).json()["total"] == 0

    assert await run_pending_jobs() == 1
    job = (await client.get(f"{API}/jobs/{job_id}")).json()
    assert job["status"] == "done" and job["progress"] == 100
    assert job["result"] == {"cases": 5001, "suites": 1, "sections": 1}
    assert (await client.get(f"{API}/projects/{pid}/cases")).json()["total"] == 5001
    assert any(j["id"] == job_id for j in (await client.get(f"{API}/admin/jobs")).json())


async def test_failed_worker_import_reports_rows_and_imports_nothing(make_client, client, proj):
    pid = proj["id"]
    text = "Title,Priority\n" + "".join(f"Case {i},High\n" for i in range(5000)) + "Broken,Whenever\n"
    r = await do_import(client, pid, text, {"title": 0, "priority": 1})
    job_id = r.json()["job_id"]
    await run_pending_jobs()
    job = (await client.get(f"{API}/jobs/{job_id}")).json()
    assert job["status"] == "failed" and "1 problem found" in job["error"]
    assert job["result"]["errors"] == [{"row": 5002, "message": 'Unknown priority "Whenever" (use Critical, High, Medium or Low)'}]
    assert (await client.get(f"{API}/projects/{pid}/cases")).json()["total"] == 0

    # Only the person who started a job (or an admin) can see it.
    roles = await role_ids(client)
    lead = make_client()
    await add_user(client, lead, "Lee Lead", [(pid, roles["Lead"])])
    assert (await lead.get(f"{API}/jobs/{job_id}")).status_code == 404
