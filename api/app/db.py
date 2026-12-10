from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.config import settings


def _make_engine(url: str):
    if settings.db_disable_pool:
        return create_async_engine(url, poolclass=NullPool)
    return create_async_engine(
        url, pool_pre_ping=True, pool_size=settings.db_pool_size, max_overflow=settings.db_max_overflow
    )


# Restricted role: row-level security limits every query to the current org.
app_engine = _make_engine(settings.database_url_app)
# Owner role: bypasses RLS. Only for flows where the org is not known yet.
system_engine = _make_engine(settings.database_url_owner)

AppSession = async_sessionmaker(app_engine, expire_on_commit=False)
SystemSession = async_sessionmaker(system_engine, expire_on_commit=False)


async def get_system_db() -> AsyncIterator[AsyncSession]:
    """Owner-role session. Use ONLY for sign-up, login lookup and invite acceptance,
    and always write org_id explicitly."""
    async with SystemSession() as session:
        async with session.begin():
            yield session
