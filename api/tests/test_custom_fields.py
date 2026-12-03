"""Custom fields (all 10 types), field sets, admin-managed case types and background jobs."""

import uuid
from types import SimpleNamespace

import pytest

from app.core.custom_fields import FieldValueError, clean_options, clean_value, display_value
from tests.helpers import API, add_user, create_project, role_ids, signup
from tests.test_repository import make_case, make_section, make_suite
from tests.test_runs import add_result, make_run, run_cases, statuses


def field(type_: str, **options):
    return SimpleNamespace(type=type_, options=clean_options(type_, options), name="F")


# ------------------------------------------------------------------ one value per type (no database)
def test_clean_value_per_type():
    member = uuid.uuid4()
    members = {member}
    dd = field("dropdown", choices=["Web", "API"])
    web, api = (c["id"] for c in dd.options["choices"])
    ms = field("multiselect", choices=["A", "B"])
    a, b = (c["id"] for c in ms.options["choices"])

    assert clean_value(field("checkbox"), True, members) is True
    assert clean_value(field("date"), "2026-12-31", members) == "2026-12-31"
    assert clean_value(field("integer"), "42", members) == 42
    assert clean_value(field("integer"), 7.0, members) == 7
    assert clean_value(dd, web, members) == web
    assert clean_value(ms, [b, a, b], members) == [b, a]
    assert clean_value(field("text"), "  one\nline  ", members) == "one line"
    assert clean_value(field("textarea"), "  plain  ", members) == "plain"
    assert clean_value(field("textarea", rich=True), "<p>Hi<script>x</script></p>", members) == "<p>Hi</p>"
    assert clean_value(field("url"), "https://example.com/x", members) == "https://example.com/x"
    assert clean_value(field("user"), str(member), members) == str(member)
    steps = clean_value(field("steps", expected=True), [{"instruction": "Do", "expected": "Done"}, {}], members)
    assert steps == [{"instruction": "Do", "expected": "Done"}]
    assert clean_value(field("steps", expected=False), [{"instruction": "Do", "expected": "x"}], members) == [{"instruction": "Do"}]
    for empty in (None, "", []):
        assert clean_value(field("text"), empty, members) is None

    bad = [
        (field("checkbox"), "yes"), (field("date"), "31/12/2026"), (field("integer"), "4.5"), (field("integer"), True),
        (field("integer"), 2**40), (dd, "nope"), (ms, "A"), (ms, [a, "zzz"]), (field("text"), "x" * 1001),
        (field("url"), "ftp://x"), (field("url"), "not a url"), (field("user"), str(uuid.uuid4())),
        (field("user"), "nobody"), (field("steps"), "text"),
    ]
    for f, value in bad:
        with pytest.raises(FieldValueError):
            clean_value(f, value, members)

    assert display_value(dd, api) == "API"
    assert display_value(ms, [a, b]) == "A, B"
    assert display_value(field("checkbox"), False) == "No"
    assert display_value(field("steps"), [{"instruction": "<p>One &amp; two</p>"}]) == "1. One & two"


def test_choice_ids_survive_a_rename():
    first = clean_options("dropdown", {"choices": ["Web", "API"]})
    renamed = clean_options("dropdown", {"choices": [{"id": first["choices"][0]["id"], "label": "Website"}, "Mobile"]}, first)
    assert renamed["choices"][0] == {"id": first["choices"][0]["id"], "label": "Website"}
    assert renamed["choices"][1]["id"] not in {c["id"] for c in first["choices"]}


def test_choice_options_are_checked():
    from fastapi import HTTPException

    for options in ({"choices": []}, {"choices": ["a", "A"]}, {"choices": ["", "b"]}):
        with pytest.raises(HTTPException):
            clean_options("dropdown", options)


# ------------------------------------------------------------------ API
@pytest.fixture
async def proj(client):
    await signup(client)
    project = await create_project(client, key="CF", name="Custom Fields")
    suite = await make_suite(client, project["id"], "Main")
    section = await make_section(client, suite["id"], "General")
    return {"pid": project["id"], "section": section["id"]}


async def make_field(client, **body):
    r = await client.post(f"{API}/admin/custom-fields", json={"entity": "case", "type": "text", "name": "Notes"} | body)
    assert r.status_code == 201, r.text
    return r.json()


async def test_case_values_are_validated_stored_and_versioned(client, proj):
    pid, section = proj["pid"], proj["section"]
    component = await make_field(client, type="dropdown", name="Component", options={"choices": ["Web", "API"]}, required=True)
    count = await make_field(client, type="integer", name="Count")
    web, api = (c["id"] for c in component["options"]["choices"])

    r = await client.post(f"{API}/projects/{pid}/cases", json={"section_id": section, "title": "No component"})
    assert r.status_code == 422 and "Fill in the required field: Component" in r.json()["detail"]
    r = await client.post(
        f"{API}/projects/{pid}/cases",
        json={"section_id": section, "title": "Bad", "custom_values": {component["id"]: web, count["id"]: "lots"}},
    )
    assert r.status_code == 422 and "Count must be a whole number" in r.json()["detail"]

    case = await make_case(client, pid, section, "Good", custom_values={component["id"]: web, count["id"]: 3, "stale-key": 1})
    assert case["custom_values"] == {component["id"]: web, count["id"]: 3}  # unknown keys are dropped

    # Editing only the title keeps the values (and doesn't re-check required fields).
    r = await client.patch(f"{API}/cases/{case['id']}", json={"version_no": 1, "title": "Good 2"})
    assert r.status_code == 200 and r.json()["custom_values"][component["id"]] == web
    r = await client.patch(f"{API}/cases/{case['id']}", json={"version_no": 2, "custom_values": {component["id"]: api}})
    assert r.status_code == 200, r.text
    assert r.json()["version_no"] == 3 and r.json()["custom_values"] == {component["id"]: api}
    v2 = (await client.get(f"{API}/cases/{case['id']}/versions/2")).json()
    assert v2["custom_values"] == {component["id"]: web, count["id"]: 3}

    # Filter the list by a custom value.
    await make_case(client, pid, section, "Web one", custom_values={component["id"]: web})
    listed = (await client.get(f"{API}/projects/{pid}/cases", params={"cf": f"{component['id']}:{api}"})).json()
    assert [c["title"] for c in listed["items"]] == ["Good 2"]


async def test_every_type_through_the_api(client, proj):
    pid, section = proj["pid"], proj["section"]
    me = (await client.get(f"{API}/me")).json()["user"]["id"]
    tags = await make_field(client, type="multiselect", name="Tags", options={"choices": ["smoke", "slow"]})
    smoke = tags["options"]["choices"][0]["id"]
    owner = await make_field(client, type="user", name="Owner")
    flag = await make_field(client, type="checkbox", name="Automated")
    values = {
        tags["id"]: [smoke],
        owner["id"]: me,
        flag["id"]: True,
        (await make_field(client, type="date", name="Due"))["id"]: "2027-01-31",
        (await make_field(client, type="url", name="Spec"))["id"]: "https://example.com/spec",
        (await make_field(client, type="textarea", name="Notes", options={"rich": True}))["id"]: "<p><b>Hi</b></p>",
        (await make_field(client, type="steps", name="Cleanup", options={"expected": False}))["id"]: [{"instruction": "<p>Undo</p>"}],
    }
    case = await make_case(client, pid, section, "All types", custom_values=values)
    assert case["custom_values"] == values
    listed = await client.get(f"{API}/projects/{pid}/cases", params={"cf": [f"{tags['id']}:{smoke}", f"{flag['id']}:true"]})
    assert listed.json()["total"] == 1
    assert (await client.get(f"{API}/projects/{pid}/cases", params={"cf": f"{flag['id']}:false"})).json()["total"] == 0


async def test_project_scope_and_inactive_fields(client, proj):
    pid, section = proj["pid"], proj["section"]
    other = await create_project(client, key="OTH", name="Other")
    scoped = await make_field(client, name="Only other", required=True, project_ids=[other["id"]])
    assert [f["id"] for f in (await client.get(f"{API}/custom-fields", params={"project_id": pid})).json()] == []
    await make_case(client, pid, section, "Not required here")  # the required field doesn't apply in this project

    r = await client.patch(f"{API}/admin/custom-fields/{scoped['id']}", json={"all_projects": True})
    assert r.json()["project_ids"] is None
    r = await client.post(f"{API}/projects/{pid}/cases", json={"section_id": section, "title": "Now required"})
    assert r.status_code == 422
    await client.patch(f"{API}/admin/custom-fields/{scoped['id']}", json={"is_active": False})
    await make_case(client, pid, section, "Inactive fields don't apply")
    assert (await client.get(f"{API}/custom-fields")).json() == []
    assert len((await client.get(f"{API}/custom-fields", params={"include_inactive": True})).json()) == 1


async def test_field_sets_decide_which_fields_apply(client, proj):
    pid, section = proj["pid"], proj["section"]
    endpoint = await make_field(client, name="Endpoint", required=True)
    general = await make_field(client, name="General notes")
    r = await client.post(f"{API}/admin/field-sets", json={"name": "API", "field_ids": [endpoint["id"]]})
    assert r.status_code == 201, r.text
    api_set = r.json()
    assert (await client.post(f"{API}/admin/field-sets", json={"name": "api"})).status_code == 409

    # Without the set, the required "Endpoint" doesn't apply and its value is dropped.
    plain = await make_case(client, pid, section, "Plain", custom_values={endpoint["id"]: "/x", general["id"]: "g"})
    assert plain["custom_values"] == {general["id"]: "g"}
    r = await client.post(f"{API}/projects/{pid}/cases", json={"section_id": section, "title": "API", "field_set_id": api_set["id"]})
    assert r.status_code == 422 and "Endpoint" in r.json()["detail"]
    api_case = await make_case(client, pid, section, "API", field_set_id=api_set["id"], custom_values={endpoint["id"]: "/tasks"})
    assert api_case["field_set_id"] == api_set["id"]

    # Moving the plain case into the set re-checks its values.
    r = await client.patch(f"{API}/cases/{plain['id']}", json={"version_no": 1, "field_set_id": api_set["id"]})
    assert r.status_code == 422
    sets = (await client.get(f"{API}/field-sets")).json()
    assert sets[0]["case_count"] == 1 and sets[0]["field_ids"] == [endpoint["id"]]
    assert (await client.delete(f"{API}/admin/field-sets/{api_set['id']}")).status_code == 204
    assert (await client.get(f"{API}/cases/{api_case['id']}")).json()["field_set_id"] is None


async def test_result_fields_and_bulk_skips_required(client, proj):
    pid, section = proj["pid"], proj["section"]
    case = await make_case(client, pid, section, "Run me")
    case2 = await make_case(client, pid, section, "Run me too")
    build = await make_field(client, entity="result", name="Build", required=True)
    run = await make_run(client, pid)
    rcs = await run_cases(client, run["id"])
    passed = (await statuses(client))["passed"]["id"]

    r = await add_result(client, rcs[0]["id"], passed)
    assert r.status_code == 422 and "Build" in r.json()["detail"]
    r = await add_result(client, rcs[0]["id"], passed, custom_values={build["id"]: "1.4.2"})
    assert r.status_code == 201, r.text
    result = r.json()["results"][0]
    assert result["custom_values"] == {build["id"]: "1.4.2"}
    r = await client.patch(f"{API}/results/{result['id']}", json={"custom_values": {build["id"]: "1.4.3"}})
    assert r.json()["results"][0]["custom_values"] == {build["id"]: "1.4.3"}
    r = await client.post(f"{API}/runs/{run['id']}/results/bulk", json={"status_id": passed, "run_case_ids": [rc["id"] for rc in rcs]})
    assert r.status_code == 200, r.text
    assert r.json()["count"] == 2  # no Build needed in bulk
    assert {rc["case_id"] for rc in await run_cases(client, run["id"])} == {case["id"], case2["id"]}


async def test_case_types_admin(client, proj):
    pid, section = proj["pid"], proj["section"]
    types = (await client.get(f"{API}/admin/case-types")).json()
    first = types[0]
    r = await client.post(f"{API}/admin/case-types", json={"name": "Exploratory"})
    assert r.status_code == 201, r.text
    explore = r.json()
    assert (await client.post(f"{API}/admin/case-types", json={"name": "exploratory"})).status_code == 409
    case = await make_case(client, pid, section, "Typed", type_id=explore["id"])

    r = await client.delete(f"{API}/admin/case-types/{explore['id']}")
    assert r.status_code == 422  # in use: say where the cases go
    r = await client.delete(f"{API}/admin/case-types/{explore['id']}", params={"move_to": first["id"]})
    assert r.status_code == 204, r.text
    moved = (await client.get(f"{API}/cases/{case['id']}")).json()
    assert moved["type_id"] == first["id"] and moved["version_no"] == 2
    r = await client.post(f"{API}/projects/{pid}/cases", json={"section_id": section, "title": "x", "type_id": explore["id"]})
    assert r.status_code == 422  # deleted types can't be chosen

    ids = [t["id"] for t in (await client.get(f"{API}/admin/case-types")).json()]
    r = await client.post(f"{API}/admin/case-types/reorder", json={"ids": list(reversed(ids))})
    assert r.status_code == 204
    assert [t["id"] for t in (await client.get(f"{API}/admin/case-types")).json()] == list(reversed(ids))
    for type_id in ids[:-1]:
        assert (await client.delete(f"{API}/admin/case-types/{type_id}", params={"move_to": ids[-1]})).status_code == 204
    assert (await client.delete(f"{API}/admin/case-types/{ids[-1]}")).status_code == 409  # the last type stays


@pytest.mark.parametrize(
    "method,path,body",
    [
        ("POST", "/admin/custom-fields", {"entity": "case", "type": "text", "name": "X"}),
        ("POST", "/admin/field-sets", {"name": "X"}),
        ("GET", "/admin/case-types", None),
        ("POST", "/admin/case-types", {"name": "X"}),
        ("GET", "/admin/jobs", None),
    ],
)
async def test_admin_field_routes_need_admin(make_client, client, proj, method, path, body):
    roles = await role_ids(client)
    lead = make_client()
    await add_user(client, lead, "Lee Lead", [(proj["pid"], roles["Lead"])])
    assert (await lead.request(method, API + path, json=body)).status_code == 403


async def test_members_read_fields_for_forms(make_client, client, proj):
    roles = await role_ids(client)
    await make_field(client, name="Visible")
    tester = make_client()
    await add_user(client, tester, "Tess Tester", [(proj["pid"], roles["Tester"])])
    assert [f["name"] for f in (await tester.get(f"{API}/custom-fields", params={"project_id": proj["pid"]})).json()] == ["Visible"]
    assert (await tester.get(f"{API}/custom-fields", params={"include_inactive": True})).status_code == 200


async def test_other_orgs_never_see_fields(make_client, client, proj):
    await make_field(client, name="Secret field")
    await client.post(f"{API}/admin/field-sets", json={"name": "Secret set"})
    other = make_client()
    await signup(other, org="Org B")
    assert (await other.get(f"{API}/custom-fields")).json() == []
    assert (await other.get(f"{API}/field-sets")).json() == []
