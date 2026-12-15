from functools import lru_cache

from urllib.parse import quote

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Azurite's documented, public development key. Never used outside local emulation.
AZURITE_CONNECTION_STRING = (
    "DefaultEndpointsProtocol=http;AccountName=devstoreaccount1;"
    "AccountKey=Eby8vdM02xNOcqFlqUwJPLlmEtlCDXJ1OUzFT50uSRZ6IFsuFq2UVErCz4I6tq/K1SZFPTOtr/KBHBeksoGMGw==;"
    "BlobEndpoint=http://azurite:10000/devstoreaccount1;"
)


class Settings(BaseSettings):
    """All infrastructure is configured through environment variables, so moving
    from local Docker to Azure is a change of values, not code."""

    model_config = SettingsConfigDict(extra="ignore")

    # The product name lives here (and in web/src/config.ts) so a rename is cheap.
    app_name: str = "TestHub"
    environment: str = "local"

    # Owner role: migrations, plus sign-up / login / invite acceptance (org not known yet).
    database_url_owner: str = "postgresql+asyncpg://testhub:testhub@db:5432/testhub"
    # Restricted role: every normal request. Row-level security applies to it.
    database_url_app: str = "postgresql+asyncpg://testhub_app:testhub_app@db:5432/testhub"
    app_db_role: str = "testhub_app"
    # Tests use NullPool so connections never outlive an event loop.
    db_disable_pool: bool = False
    # Connections per pool (each process has two: app and owner role). Production sets these low:
    # B1ms allows 35 connections in all, shared by up to 3 replicas (infra/modules/app.bicep).
    db_pool_size: int = 10
    db_max_overflow: int = 10
    # Deployed (5D): the two URLs are built from these parts, so passwords come from Key Vault as
    # separate secrets and no URL with a password in it is stored anywhere.
    db_host: str | None = None
    db_name: str = "testhub"
    db_owner_user: str = "testhub"
    db_owner_password: str | None = None
    app_db_password: str | None = None
    db_ssl: str = "require"  # Azure requires TLS; the local production check sets "disable"

    web_url: str = "http://localhost:5173"
    cors_origins: list[str] = ["http://localhost:5173"]
    cookie_name: str = "testhub_session"
    cookie_secure: bool = False
    session_ttl_seconds: int = 14 * 24 * 3600
    # Personal API tokens (Phase 3A): requests per minute per token.
    token_rate_limit_per_minute: int = 600
    # Project dashboard, matrix and overview answers are kept this long (app.core.cache, 5D-L).
    dashboard_cache_seconds: int = 60

    storage_connection_string: str = AZURITE_CONNECTION_STRING
    storage_container: str = "attachments"
    blob_public_endpoint: str = "http://localhost:10000/devstoreaccount1"
    # Deployed (5D): the storage account's blob address. When set, TestHub signs in to storage
    # with its managed identity and signs links with a user delegation key; account keys are off.
    storage_account_url: str | None = None
    sas_ttl_minutes: int = 15
    max_attachment_bytes: int = 25 * 1024 * 1024

    smtp_host: str = "mailpit"
    smtp_port: int = 1025
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_starttls: bool = False
    email_from: str = "TestHub <no-reply@testhub.local>"

    invite_ttl_days: int = 7

    # 5A: public sign-up is off; the organisations below are created at startup instead.
    # Tests turn sign-up on so each test can make its own organisation.
    allow_signup: bool = False
    # The QA team's organisation and its built-in admin (a shared login, not a mailbox).
    org_name: str = "cloudlex"
    org_admin_email: str = "admin@cloudlex.com"
    org_admin_password: str | None = None  # .env / Key Vault only; unset = not created
    # The developers' testing organisation.
    dev_org_name: str = "cloudlex-dev"
    dev_org_admin_email: str = "devadmin@cloudlex.com"
    dev_org_admin_password: str | None = None

    # Sign-in limits: lock an account after this many wrong passwords in a row, and limit
    # failed attempts per client address.
    login_max_failures: int = 10
    login_lock_minutes: int = 15
    login_max_failures_per_ip: int = 30
    password_reset_ttl_minutes: int = 60
    admin_reset_ttl_hours: int = 24

    # OAuth (5B): Claude and ChatGPT on the web connect as each person. Apps may only register
    # sign-in return addresses on these hosts, so nobody can set up a look-alike app that sends
    # TestHub access to their own site. Loopback (localhost, 127.0.0.1) is for Claude Code.
    oauth_redirect_hosts: list[str] = ["claude.ai", "claude.com", "chatgpt.com", "localhost", "127.0.0.1"]
    oauth_access_token_minutes: int = 60
    oauth_request_minutes: int = 10  # time to sign in and approve
    oauth_code_minutes: int = 5
    oauth_registrations_per_hour: int = 20  # per client address

    # Browser extension (5C): the IDs of TestHub's own extension builds (fixed by the public key in
    # extension/manifest.json; a store listing adds its own ID). Exactly these are trusted: their
    # chrome-extension:// origins may call the API and upload files, and their
    # https://<id>.chromiumapp.org/ addresses may receive a sign-in.
    extension_ids: list[str] = ["lkapmgfianiihmcdmjdeilfbppihnmbk"]
    # Folder holding the extension zip TestHub offers and its version.json (written by
    # `npm run zip`). The panel compares its own build with it and asks people to update.
    extension_dir: str = "/extension"

    # Production image (5D): the built web app, served by the API. Unset locally (Vite serves it).
    static_dir: str | None = None
    # Scale to zero (5D): while a job runs, the worker requests this address every minute so the
    # platform doesn't stop the app mid-job. Unset locally.
    keep_awake_url: str | None = None

    @model_validator(mode="after")
    def _database_urls_from_parts(self) -> "Settings":
        if self.db_host:
            ssl = f"?ssl={self.db_ssl}" if self.db_ssl and self.db_ssl != "disable" else ""

            def url(user: str, password: str | None) -> str:
                return (
                    f"postgresql+asyncpg://{quote(user, safe='')}:{quote(password or '', safe='')}"
                    f"@{self.db_host}:5432/{self.db_name}{ssl}"
                )

            self.database_url_owner = url(self.db_owner_user, self.db_owner_password)
            self.database_url_app = url(self.app_db_role, self.app_db_password)
        return self

    @property
    def extension_origins(self) -> list[str]:
        return [f"chrome-extension://{i}" for i in self.extension_ids]

    @property
    def allowed_origins(self) -> list[str]:
        """Origins that may call the API from a browser: the web app's, plus the extension's."""
        return [*self.cors_origins, *self.extension_origins]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
