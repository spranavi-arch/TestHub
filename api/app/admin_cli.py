"""Server commands for TestHub's operators (5A).

    python -m app.admin_cli reset-builtin-password [--email devadmin@cloudlex.com]
    python -m app.admin_cli ensure-db-role

Gives a built-in admin (a shared login with no mailbox, so "Forgot password" can't help) a new
temporary password, printed once. It must be changed at the next sign-in. Every other sign-in of
that account ends. Locally: `docker compose exec api python -m app.admin_cli reset-builtin-password`.
"""

import argparse
import asyncio
import re
import secrets
import sys

from sqlalchemy import select, text

from app.config import settings
from app.core.activity import log_activity
from app.core.security import destroy_user_sessions, hash_password
from app.db import SystemSession, system_engine
from app.models import User


async def reset_builtin_password(email: str) -> str:
    """Returns the new temporary password. Raises LookupError if there's no such built-in admin."""
    password = secrets.token_urlsafe(12)
    async with SystemSession() as db, db.begin():
        user = await db.scalar(select(User).where(User.email == email.lower()).with_for_update())
        if user is None or not user.is_builtin:
            raise LookupError(f"{email} is not a built-in admin")
        user.password_hash = hash_password(password)
        user.must_change_password = True
        user.failed_logins = 0
        user.locked_until = None
        user.is_active = True
        await log_activity(
            db, org_id=user.org_id, actor_id=None, action="user.password_reset", entity_type="user",
            entity_id=user.id, diff={"user": user.name, "email": user.email, "by": "server command"},
        )
    await destroy_user_sessions(user.id)
    return password


async def ensure_db_role() -> str:
    """Creates the restricted role every request uses (row-level security applies to it), or
    resets its password and limits if it exists. Locally docker/postgres/init.sh does this; on
    Azure the migrate job runs it before the migrations. Returns "created" or "updated"."""
    role, password = settings.app_db_role, settings.app_db_password
    if not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", role):
        raise ValueError("APP_DB_ROLE must be a plain lowercase identifier")
    if not password:
        raise ValueError("APP_DB_PASSWORD is not set")
    literal = "'" + password.replace("'", "''") + "'"  # CREATE/ALTER ROLE can't take a bound value
    async with system_engine.begin() as conn:
        exists = await conn.scalar(text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": role})
        if exists:
            # Only the password: on Azure the server admin isn't a superuser, and PostgreSQL lets
            # only superusers name (NO)BYPASSRLS or (NO)SUPERUSER in ALTER ROLE.
            await conn.exec_driver_sql(f"ALTER ROLE {role} WITH LOGIN PASSWORD {literal}")
        else:
            await conn.exec_driver_sql(
                f"CREATE ROLE {role} WITH LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE PASSWORD {literal}"
            )
        bypasses = await conn.scalar(text("SELECT rolbypassrls OR rolsuper FROM pg_roles WHERE rolname = :r"), {"r": role})
    if bypasses:
        raise ValueError(f"Role {role} bypasses row-level security; it must not. Fix it by hand.")
    await system_engine.dispose()
    return "updated" if exists else "created"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.admin_cli", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    reset = sub.add_parser("reset-builtin-password", help="Give a built-in admin a new temporary password")
    reset.add_argument("--email", default=settings.org_admin_email, help=f"default: {settings.org_admin_email}")
    sub.add_parser("ensure-db-role", help="Create or update the restricted database role (before migrations)")
    args = parser.parse_args(argv)

    if args.command == "ensure-db-role":
        try:
            outcome = asyncio.run(ensure_db_role())
        except ValueError as e:
            print(e, file=sys.stderr)
            return 1
        print(f"Database role {settings.app_db_role}: {outcome}")
        return 0

    if args.command == "reset-builtin-password":
        try:
            password = asyncio.run(reset_builtin_password(args.email))
        except LookupError as e:
            print(e, file=sys.stderr)
            return 1
        print(f"New temporary password for {args.email.lower()}: {password}")
        print("Sign in with it: TestHub then asks for a new password before anything else.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
