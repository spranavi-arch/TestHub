import asyncio
import os

from alembic import context
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

# Migrations always run as the owner role. Tests point DATABASE_URL_OWNER at the test database;
# deployed, the URL is built from DB_HOST and the owner password (see app.config).
DATABASE_URL = os.environ.get("DATABASE_URL_OWNER") if not os.environ.get("DB_HOST") else None
if DATABASE_URL is None:
    from app.config import Settings

    DATABASE_URL = Settings().database_url_owner


def do_run_migrations(connection) -> None:
    context.configure(connection=connection, target_metadata=None)
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    engine = create_async_engine(DATABASE_URL, poolclass=NullPool)
    async with engine.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await engine.dispose()


if context.is_offline_mode():
    raise SystemExit("Offline migrations are not supported.")

asyncio.run(run_migrations_online())
