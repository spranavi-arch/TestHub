"""Row-level security: one org can never see or write another org's data."""

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.config import get_settings
from tests.helpers import API, add_user, create_project, signup


@pytest.fixture
async def two_orgs(make_client):
    a, b = make_client(), make_client()
    me_a = await signup(a, org="Org A")
    me_b = await signup(b, org="Org B")
    project_a = await create_project(a, key="AAA", name="Secret A")
    a_member = make_client()
    member = await add_user(a, a_member, "Alice Member")
    return {"a": a, "b": b, "me_a": me_a, "me_b": me_b, "project_a": project_a, "member_a": member}


async def test_api_hides_other_orgs(two_orgs):
    b, project_a = two_orgs["b"], two_orgs["project_a"]
    member_id = two_orgs["member_a"]["user"]["id"]

    assert (await b.get(f"{API}/projects")).json() == []
    assert (await b.get(f"{API}/projects/{project_a['id']}")).status_code == 404
    assert (await b.get(f"{API}/projects/{project_a['id']}/activity")).status_code == 404
    assert (await b.patch(f"{API}/projects/{project_a['id']}", json={"name": "pwned"})).status_code == 404
    assert (await b.patch(f"{API}/admin/users/{member_id}", json={"is_active": False})).status_code == 404

    b_users = {u["email"] for u in (await b.get(f"{API}/users")).json()}
    assert b_users == {two_orgs["me_b"]["user"]["email"]}
    b_roles = (await b.get(f"{API}/roles")).json()
    a_roles = (await two_orgs["a"].get(f"{API}/roles")).json()
    assert not {r["id"] for r in b_roles} & {r["id"] for r in a_roles}


async def test_project_key_can_repeat_across_orgs(two_orgs):
    await create_project(two_orgs["b"], key="AAA", name="Same key, other org")


async def test_database_enforces_isolation_for_app_role(two_orgs):
    """Bypass the API entirely: the restricted DB role itself cannot cross tenants."""
    org_a = two_orgs["me_a"]["org"]["id"]
    org_b = two_orgs["me_b"]["org"]["id"]
    engine = create_async_engine(get_settings().database_url_app, poolclass=NullPool)
    try:
        async with engine.begin() as conn:
            # No tenant set: nothing is visible.
            assert (await conn.execute(text("SELECT count(*) FROM projects"))).scalar_one() == 0
            assert (await conn.execute(text("SELECT count(*) FROM users"))).scalar_one() == 0

        async with engine.begin() as conn:
            await conn.execute(text("SELECT set_config('app.org_id', :o, true)"), {"o": org_b})
            assert (await conn.execute(text("SELECT count(*) FROM projects"))).scalar_one() == 0
            assert (await conn.execute(text("SELECT count(*) FROM organizations"))).scalar_one() == 1
            # Updates to another org's rows silently match nothing.
            result = await conn.execute(text("UPDATE projects SET name = 'pwned'"))
            assert result.rowcount == 0

        with pytest.raises(DBAPIError, match="row-level security"):
            async with engine.begin() as conn:
                await conn.execute(text("SELECT set_config('app.org_id', :o, true)"), {"o": org_b})
                await conn.execute(
                    text("INSERT INTO projects (id, org_id, number, key, name) VALUES (:id, :org, 99, 'X', 'x')"),
                    {"id": str(uuid.uuid4()), "org": org_a},
                )

        async with engine.begin() as conn:
            await conn.execute(text("SELECT set_config('app.org_id', :o, true)"), {"o": org_a})
            assert (await conn.execute(text("SELECT count(*) FROM projects"))).scalar_one() == 1
    finally:
        await engine.dispose()


async def test_every_tenant_table_has_row_level_security(owner_engine):
    """Any table with an org_id column (including ones added later) must be tenant-isolated."""
    async with owner_engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT c.relname, c.relrowsecurity, "
                    "  EXISTS (SELECT 1 FROM pg_policies p WHERE p.tablename = c.relname AND p.policyname = 'tenant_isolation') "
                    "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                    "WHERE n.nspname = 'public' AND c.relkind = 'r' "
                    "  AND EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid = c.oid AND a.attname = 'org_id' AND NOT a.attisdropped)"
                )
            )
        ).all()
    tables = {name: (rls, policy) for name, rls, policy in rows}
    assert {"jobs", "custom_fields", "field_sets", "field_set_fields", "import_mappings"} <= set(tables)
    unprotected = sorted(name for name, (rls, policy) in tables.items() if not (rls and policy))
    assert unprotected == []
