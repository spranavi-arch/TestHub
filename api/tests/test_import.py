"""CSV import of test cases from spreadsheets."""

import json

import pytest

from app.core.csv_import import build_cases, guess_mapping, parse_estimate, parse_priority, read_csv
from app.core.richtext import repair_escaped, to_rich
from tests.helpers import API, add_user, create_project, role_ids, signup

ONE_ROW_PER_STEP = (
    "Suite,Section,Test Case Title,Steps,Expected Result,Priority,Type,Estimate\n"
    "Tasks,Scheduling,Create a task,Open Tasks,Task list shows,High,Functional,15\n"
    ",,,Click New,Form opens,,,\n"
    ",,,Save,Task appears,,,\n"
    ",,Delete a task,Open a task,,Low,,1h 30m\n"
    "Billing,,Send invoice,Open invoice,Sent,,,\n"
)

NUMBERED = (
    "Title;Steps;Expected\n"
    'Log in;"1. Open login\n2. Enter password\n3. Submit";"1. Form shows\n2. Masked\n3. Dashboard opens"\n'
)


def files(text: str, name: str = "cases.csv"):
    return {"file": (name, text.encode(), "text/csv")}


@pytest.fixture
async def project(client):
    await signup(client)
    return await create_project(client, key="IMP", name="Import Me")


# ------------------------------------------------------------------ parsing
def test_guess_mapping_from_headers():
    parsed = read_csv(ONE_ROW_PER_STEP.encode())
    assert guess_mapping(parsed.headers) == {
        "suite": 0, "section": 1, "title": 2, "steps": 3, "expected": 4, "priority": 5, "type": 6, "estimate": 7,
    }


def test_one_row_per_step_layout():
    parsed = read_csv(ONE_ROW_PER_STEP.encode())
    cases, errors = build_cases(parsed, guess_mapping(parsed.headers), {"functional": "Functional"})
    assert errors == []
    assert [(c.suite, c.section, c.title, len(c.steps)) for c in cases] == [
        ("Tasks", "Scheduling", "Create a task", 3),
        ("Tasks", "Scheduling", "Delete a task", 1),  # suite and section carry down
        ("Billing", "General", "Send invoice", 1),  # a new suite starts in General
    ]
    assert cases[0].steps[1] == {"instruction": "<p>Click New</p>", "expected": "<p>Form opens</p>"}
    assert cases[0].priority == "high" and cases[0].type_name == "Functional" and cases[0].estimate == 15
    assert cases[1].estimate == 90


def test_numbered_cells_and_semicolons():
    parsed = read_csv(NUMBERED.encode())
    assert parsed.delimiter == ";"
    cases, errors = build_cases(parsed, guess_mapping(parsed.headers), {})
    assert errors == []
    assert [s["instruction"] for s in cases[0].steps] == ["<p>Open login</p>", "<p>Enter password</p>", "<p>Submit</p>"]
    assert cases[0].steps[2]["expected"] == "<p>Dashboard opens</p>"
    assert cases[0].suite == "Imported" and cases[0].section == "General"


def test_html_cells_keep_their_formatting():
    """4F: a CSV exported from another tool as HTML keeps its formatting instead of showing tags."""
    text = 'Title,Preconditions,Steps,Expected\nLogin,"<p>Signed <b>out</b></p>","<p>Go to <strong>Login</strong></p>","x < y"\n'
    parsed = read_csv(text.encode())
    cases, errors = build_cases(parsed, guess_mapping(parsed.headers), {})
    assert errors == []
    assert cases[0].preconditions == "<p>Signed <b>out</b></p>"
    assert cases[0].steps[0] == {"instruction": "<p>Go to <strong>Login</strong></p>", "expected": "<p>x &lt; y</p>"}


def test_text_from_tools_becomes_editor_html():
    assert to_rich("1. Go to Tasks\n2. Click **New**") == "<ol><li><p>Go to Tasks</p></li><li><p>Click <strong>New</strong></p></li></ol>"
    assert to_rich("Open it\nthen `save`") == "<p>Open it<br>then <code>save</code></p>"
    assert to_rich("<p>Kept <em>as is</em></p>") == "<p>Kept <em>as is</em></p>"
    assert to_rich("<script>x</script> 2 < 3") == "<p>&lt;script&gt;x&lt;/script&gt; 2 &lt; 3</p>"
    assert to_rich("  ") == ""
    # The repair for text imported before the fix.
    assert repair_escaped("<p>&lt;p&gt;Step&lt;/p&gt;</p>") == "<p>Step</p>"
    assert repair_escaped("<p>x &lt; y</p>") == "<p>x &lt; y</p>"
    assert repair_escaped("<p>a</p>") == "<p>a</p>"


@pytest.mark.parametrize("raw,expected", [("P0", "critical"), ("Major", "high"), ("normal", "medium"), ("trivial", "low"), ("soon", None)])
def test_priority_words(raw, expected):
    assert parse_priority(raw) == expected


@pytest.mark.parametrize("raw,expected", [("30", 30), ("45m", 45), ("2h", 120), ("1.5h", 90), ("1h 15m", 75), ("a while", None)])
def test_estimates(raw, expected):
    assert parse_estimate(raw) == expected


def test_errors_carry_spreadsheet_row_numbers():
    text = "Title,Priority,Type\nGood,High,\n,,\nBad priority,Sometimes,\nBad type,,Exploratory\n"
    parsed = read_csv(text.encode())
    _, errors = build_cases(parsed, guess_mapping(parsed.headers), {"functional": "Functional"})
    assert [(row, msg.split(" ")[0]) for row, msg in errors] == [(4, "Unknown"), (5, "Unknown")]


# ------------------------------------------------------------------ endpoints
async def test_preview_then_import(client, project):
    pid = project["id"]
    r = await client.post(f"{API}/projects/{pid}/cases/import/preview", files=files(ONE_ROW_PER_STEP))
    assert r.status_code == 200, r.text
    preview = r.json()
    assert preview["row_count"] == 5 and preview["mapping"]["title"] == 2

    r = await client.post(
        f"{API}/projects/{pid}/cases/import",
        files=files(ONE_ROW_PER_STEP), data={"mapping": json.dumps(preview["mapping"])},
    )
    assert r.status_code == 200, r.text
    assert r.json() == {"cases": 3, "suites": 2, "sections": 2}

    page = (await client.get(f"{API}/projects/{pid}/cases")).json()
    assert [c["key"] for c in page["items"]] == ["IMP-1", "IMP-2", "IMP-3"]
    first = (await client.get(f"{API}/cases/{page['items'][0]['id']}")).json()
    assert first["version_no"] == 1 and len(first["steps"]) == 3

    activity = (await client.get(f"{API}/projects/{pid}/activity")).json()
    assert activity[0]["action"] == "cases.imported" and activity[0]["diff"]["count"] == 3


async def test_import_reuses_existing_suites_and_sections(client, project):
    pid = project["id"]
    suite = (await client.post(f"{API}/projects/{pid}/suites", json={"name": "Tasks"})).json()
    await client.post(f"{API}/suites/{suite['id']}/sections", json={"name": "Scheduling"})
    mapping = {"suite": 0, "section": 1, "title": 2}
    r = await client.post(f"{API}/projects/{pid}/cases/import", files=files("Suite,Section,Title\ntasks,SCHEDULING,One\n"), data={"mapping": json.dumps(mapping)})
    assert r.json() == {"cases": 1, "suites": 0, "sections": 0}


async def test_one_bad_row_rejects_the_whole_file(client, project):
    pid = project["id"]
    text = "Title,Priority\nFine,High\nBroken,Whenever\n"
    r = await client.post(f"{API}/projects/{pid}/cases/import", files=files(text), data={"mapping": json.dumps({"title": 0, "priority": 1})})
    assert r.status_code == 422
    assert r.json()["errors"] == [{"row": 3, "message": 'Unknown priority "Whenever" (use Critical, High, Medium or Low)'}]
    assert (await client.get(f"{API}/projects/{pid}/cases")).json()["total"] == 0


async def test_file_limits(client, project):
    pid = project["id"]
    r = await client.post(f"{API}/projects/{pid}/cases/import/preview", files=files(""))
    assert r.status_code == 422 and "empty" in r.json()["detail"]
    too_many = "Title\n" + "".join(f"Case {i}\n" for i in range(5001))
    r = await client.post(f"{API}/projects/{pid}/cases/import/preview", files=files(too_many))
    assert r.status_code == 200 and r.json()["background"] is True  # large files run in the worker
    way_too_many = "Title\n" + "".join(f"C{i}\n" for i in range(50_001))
    r = await client.post(f"{API}/projects/{pid}/cases/import/preview", files=files(way_too_many))
    assert r.status_code == 422 and "50,000" in r.json()["detail"]
    r = await client.post(f"{API}/projects/{pid}/cases/import", files=files("Title\nx\n"), data={"mapping": "not json"})
    assert r.status_code == 422


async def test_tester_cannot_import(make_client, client, project):
    roles = await role_ids(client)
    tester = make_client()
    await add_user(client, tester, "Tess Tester", [(project["id"], roles["Tester"])])
    r = await tester.post(f"{API}/projects/{project['id']}/cases/import/preview", files=files(ONE_ROW_PER_STEP))
    assert r.status_code == 403
