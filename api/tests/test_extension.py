"""Browser extension (5C): TestHub's own Chrome/Edge extension signs in with OAuth and records
results with screenshots, as the person."""

from app.config import settings
from tests.helpers import API, signup
from tests.test_mcp import _mcp_running  # noqa: F401 - session fixture for /api/mcp
from tests.test_oauth import bearer, exchange, pkce, refresh, register, request_id, start
from tests.test_runs import make_run, proj, run_cases, statuses  # noqa: F401 - fixture

EXT_ID = settings.extension_ids[0]
EXT_ORIGIN = f"chrome-extension://{EXT_ID}"
EXT_REDIRECT = f"https://{EXT_ID}.chromiumapp.org/oauth"


async def connect_extension(browser, app, *, resource: str | None = None) -> tuple[dict, str]:
    r = await register(app, EXT_REDIRECT)
    assert r.status_code == 201, r.text
    client_id = r.json()["client_id"]
    verifier, challenge = pkce()
    rid = request_id(await start(app, client_id, challenge, EXT_REDIRECT, resource=resource or ""))
    consent = (await browser.get(f"{API}/oauth/requests/{rid}")).json()
    assert consent["kind"] == "extension" and consent["app_name"] == "TestHub browser extension"
    assert consent["write_allowed"] is True and consent["refused"] is None
    # Whatever the page sends, the extension records results, so it gets write access.
    r = await browser.post(f"{API}/oauth/requests/{rid}", json={"decision": "allow", "scope": "read"})
    assert r.status_code == 200, r.text
    code = r.json()["redirect_url"].split("code=")[1].split("&")[0]
    r = await exchange(app, client_id, code, verifier, EXT_REDIRECT)
    assert r.status_code == 200, r.text
    return r.json(), client_id


def ext(token: str) -> dict:
    return bearer(token) | {"origin": EXT_ORIGIN}


async def settings_patch(client, **body):
    r = await client.patch(f"{API}/admin/settings", json=body)
    assert r.status_code == 200, r.text


async def test_only_testhubs_own_extension_may_register(client):
    await signup(client)
    assert (await register(client, EXT_REDIRECT)).status_code == 201
    other = await register(client, "https://abcdefghijklmnopabcdefghijklmnop.chromiumapp.org/oauth")
    assert other.status_code == 400 and other.json()["error"] == "invalid_redirect_uri"
    # http, or a look-alike host, is not the extension.
    assert (await register(client, f"http://{EXT_ID}.chromiumapp.org/oauth")).status_code == 400
    assert (await register(client, f"https://{EXT_ID}.chromiumapp.org.evil.example/")).status_code == 400


async def test_extension_records_results_with_screenshots(client, make_client, proj):  # noqa: F811 - pytest fixture
    tokens, _ = await connect_extension(client, make_client())
    assert tokens["scope"].startswith("write")
    s = await statuses(client)
    run = await make_run(client, proj["pid"])
    app = make_client()  # the extension: no cookies, its own origin

    # What the side panel reads.
    project = (await app.get(f"{API}/projects/{proj['pid']}", headers=ext(tokens["access_token"]))).json()
    assert "test_run.edit" in project["my_permissions"]
    items = (await app.get(f"{API}/runs/{run['id']}/cases", headers=ext(tokens["access_token"]))).json()["items"]
    assert {i["section_id"] for i in items} == {proj["sched"]["id"], proj["invoices"]["id"]}
    assert {i["suite_id"] for i in items} == {proj["tasks"]["id"], proj["billing"]["id"]}

    # Failed for two cases, then a screenshot for each new result.
    r = await app.post(
        f"{API}/runs/{run['id']}/results/bulk", headers=ext(tokens["access_token"]),
        json={"run_case_ids": [items[0]["id"], items[1]["id"]], "status_id": s["failed"]["id"], "comment": "<p>Broken</p>"},
    )
    assert r.status_code == 200, r.text
    for x in r.json()["results"]:
        up = await app.post(
            f"{API}/attachments", headers=ext(tokens["access_token"]),
            json={"owner_type": "result", "owner_id": x["result_id"], "filename": "screenshot.png", "size": 2048, "mime": "image/png"},
        )
        assert up.status_code == 201, up.text
        assert up.json()["upload_url"]

    # A new run from one section.
    r = await app.post(
        f"{API}/projects/{proj['pid']}/runs", headers=ext(tokens["access_token"]),
        json={"name": "From the extension", "selection": {"mode": "filter", "filter": {"section_ids": [proj["sched"]["id"]]}}},
    )
    assert r.status_code == 201, r.text
    assert len(await run_cases(client, r.json()["id"])) == 2


async def test_other_origins_are_still_blocked(client, make_client, proj):  # noqa: F811 - pytest fixture
    tokens, _ = await connect_extension(client, make_client())
    app = make_client()
    stranger = bearer(tokens["access_token"]) | {"origin": "chrome-extension://abcdefghijklmnopabcdefghijklmnop"}
    r = await app.post(f"{API}/projects/{proj['pid']}/runs", headers=stranger, json={"name": "x"})
    assert r.status_code == 403 and r.json()["detail"] == "Cross-origin request blocked"
    pre = await app.options(
        f"{API}/projects", headers={"origin": EXT_ORIGIN, "access-control-request-method": "POST"}
    )
    assert pre.headers.get("access-control-allow-origin") == EXT_ORIGIN


async def test_extension_has_its_own_switch(client, make_client, proj):  # noqa: F811 - pytest fixture
    tokens, client_id = await connect_extension(client, make_client())
    app = make_client()
    # Everyone's Profile page reads the switch from here.
    assert (await client.get(f"{API}/me/tokens/policy")).json()["extension_enabled"] is True
    # Claude off, tokens read-only, tokens off: the extension still works and still writes.
    await settings_patch(client, mcp_enabled=False, tokens_read_only=True)
    r = await app.post(f"{API}/projects/{proj['pid']}/runs", headers=ext(tokens["access_token"]), json={"name": "Still works"})
    assert r.status_code == 201, r.text
    await settings_patch(client, api_tokens_enabled=False)
    assert (await app.get(f"{API}/me", headers=ext(tokens["access_token"]))).status_code == 200
    r = await refresh(app, client_id, tokens["refresh_token"])
    assert r.status_code == 200 and r.json()["scope"].startswith("write"), r.text
    tokens = r.json()

    # "Browser extension" off: it stops, and connecting again is refused.
    await settings_patch(client, api_tokens_enabled=True, mcp_enabled=True, tokens_read_only=False, extension_enabled=False)
    r = await app.get(f"{API}/me", headers=ext(tokens["access_token"]))
    assert r.status_code == 401 and "browser extension is turned off" in r.text
    client_id2 = (await register(app, EXT_REDIRECT)).json()["client_id"]
    rid = request_id(await start(app, client_id2, pkce()[1], EXT_REDIRECT, resource=""))
    consent = (await client.get(f"{API}/oauth/requests/{rid}")).json()
    assert "browser extension is turned off" in consent["refused"]
    assert (await client.post(f"{API}/oauth/requests/{rid}", json={"decision": "allow"})).status_code == 403
    assert (await client.get(f"{API}/admin/settings")).json()["extension_enabled"] is False
    assert (await client.get(f"{API}/me/tokens/policy")).json()["extension_enabled"] is False


async def test_extension_sign_in_is_not_a_claude_connection(client, make_client):
    await signup(client)
    tokens, _ = await connect_extension(client, make_client())
    raw = make_client()
    r = await raw.post(
        "/api/mcp", headers=bearer(tokens["access_token"]) | {"accept": "application/json, text/event-stream"},
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
    )
    assert r.status_code == 403 and "browser extension" in r.text
    # It is listed with the other connected apps.
    listed = (await client.get(f"{API}/me/connections")).json()
    assert [c["app_name"] for c in listed] == ["TestHub browser extension"]


async def test_latest_extension_build_is_offered(client, tmp_path, monkeypatch):
    # The panel asks which build TestHub offers, before or after signing in, from its own origin.
    monkeypatch.setattr(settings, "extension_dir", str(tmp_path))
    r = await client.get(f"{API}/extension/latest", headers={"origin": EXT_ORIGIN})
    assert r.status_code == 404
    (tmp_path / "version.json").write_text('{"version": "0.1.0", "build": "abc123"}', "utf-8")
    r = await client.get(f"{API}/extension/latest", headers={"origin": EXT_ORIGIN})
    assert r.status_code == 200
    assert r.json() == {"version": "0.1.0", "build": "abc123", "download": "/extension/testhub-extension.zip"}
    assert r.headers["access-control-allow-origin"] == EXT_ORIGIN
