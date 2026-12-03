from tests.helpers import API, add_user, signup, unique_email


async def test_signup_seeds_org_admin_and_roles(client):
    me = await signup(client, org="Acme QA", name="Ada Lovelace")
    assert me["app_name"] == "TestHub"
    assert me["user"]["is_admin"] is True
    assert me["user"]["initials"] == "AL"
    assert me["org"]["name"] == "Acme QA"

    roles = (await client.get(f"{API}/roles")).json()
    assert sorted(r["name"] for r in roles) == ["Lead", "Tester"]
    assert all(r["is_system"] for r in roles)


async def test_duplicate_email_rejected(make_client):
    email = unique_email()
    await signup(make_client(), email=email)
    r = await make_client().post(
        f"{API}/auth/signup", json={"org_name": "Other", "name": "X", "email": email.upper(), "password": "password123"}
    )
    assert r.status_code == 409


async def test_login_logout_and_me(make_client):
    email = unique_email()
    await signup(make_client(), email=email)

    browser = make_client()
    assert (await browser.get(f"{API}/me")).status_code == 401

    bad = await browser.post(f"{API}/auth/login", json={"email": email, "password": "wrong-password"})
    assert bad.status_code == 401
    unknown = await browser.post(f"{API}/auth/login", json={"email": unique_email(), "password": "password123"})
    assert unknown.status_code == 401
    assert bad.json()["detail"] == unknown.json()["detail"]  # doesn't reveal which emails exist

    ok = await browser.post(f"{API}/auth/login", json={"email": email.upper(), "password": "password123"})
    assert ok.status_code == 200
    assert (await browser.get(f"{API}/me")).json()["user"]["email"] == email

    assert (await browser.post(f"{API}/auth/logout")).status_code == 204
    assert (await browser.get(f"{API}/me")).status_code == 401


async def test_deactivated_user_is_signed_out_and_cannot_log_in(make_client):
    admin = make_client()
    await signup(admin)
    tester = make_client()
    me = await add_user(admin, tester, "Tess Tester")
    assert (await tester.get(f"{API}/me")).status_code == 200

    r = await admin.patch(f"{API}/admin/users/{me['user']['id']}", json={"is_active": False})
    assert r.status_code == 200
    assert (await tester.get(f"{API}/me")).status_code == 401

    login = await make_client().post(
        f"{API}/auth/login", json={"email": me["user"]["email"], "password": "password123"}
    )
    assert login.status_code == 403


async def test_admin_cannot_lock_themselves_out(client):
    me = await signup(client)
    r = await client.patch(f"{API}/admin/users/{me['user']['id']}", json={"is_admin": False})
    assert r.status_code == 400


async def test_profile_and_password_change(make_client):
    email = unique_email()
    browser = make_client()
    await signup(browser, email=email)
    other_device = make_client()
    await other_device.post(f"{API}/auth/login", json={"email": email, "password": "password123"})

    r = await browser.patch(f"{API}/me", json={"name": "Grace Hopper", "theme": "dark", "timezone": "Asia/Kolkata"})
    assert r.status_code == 200
    assert r.json()["initials"] == "GH" and r.json()["theme"] == "dark"

    wrong = await browser.post(f"{API}/me/password", json={"current_password": "nope", "new_password": "newpassword1"})
    assert wrong.status_code == 400
    ok = await browser.post(
        f"{API}/me/password", json={"current_password": "password123", "new_password": "newpassword1"}
    )
    assert ok.status_code == 204

    assert (await browser.get(f"{API}/me")).status_code == 200  # this browser stays signed in
    assert (await other_device.get(f"{API}/me")).status_code == 401  # other sessions end
    old = await make_client().post(f"{API}/auth/login", json={"email": email, "password": "password123"})
    assert old.status_code == 401


async def test_foreign_origin_is_blocked(client):
    r = await client.post(
        f"{API}/auth/signup",
        headers={"origin": "https://evil.example"},
        json={"org_name": "X", "name": "X", "email": unique_email(), "password": "password123"},
    )
    assert r.status_code == 403
