"""Blob storage: Azurite locally, Azure Blob Storage when deployed.

The browser uploads and downloads directly with short-lived SAS links, so file bytes never
pass through the API.

Two ways to reach storage:
- locally, a connection string with Azurite's well-known key; links are signed with that key;
- deployed (STORAGE_ACCOUNT_URL set), the app's managed identity: account keys are turned off,
  and links are signed with a *user delegation key* that Azure issues to the identity. No storage
  key exists anywhere to leak.
"""

import asyncio
import logging
import threading
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from urllib.parse import quote

from azure.core.exceptions import ResourceExistsError
from azure.storage.blob import (
    BlobSasPermissions,
    BlobServiceClient,
    CorsRule,
    generate_blob_sas,
)

from app.config import settings

log = logging.getLogger(__name__)


def _client() -> BlobServiceClient:
    if settings.storage_account_url:
        return _identity_client()
    return BlobServiceClient.from_connection_string(settings.storage_connection_string)


@lru_cache
def _identity_client() -> BlobServiceClient:
    # Imported here so local development doesn't need azure-identity's start-up work.
    from azure.identity import DefaultAzureCredential

    return BlobServiceClient(settings.storage_account_url, credential=DefaultAzureCredential())


# A user delegation key is valid for up to 7 days; ask for 12 hours and renew an hour before it
# ends, so asking Azure for one (a network call) happens about twice a day.
DELEGATION_HOURS = 12
_delegation_lock = threading.Lock()
_delegation: dict = {"key": None, "expires": datetime.min.replace(tzinfo=UTC)}


def _delegation_key(client: BlobServiceClient, now: datetime):
    with _delegation_lock:
        if _delegation["key"] is None or _delegation["expires"] - now < timedelta(hours=1):
            expires = now + timedelta(hours=DELEGATION_HOURS)
            _delegation["key"] = client.get_user_delegation_key(now - timedelta(minutes=5), expires)
            _delegation["expires"] = expires
        return _delegation["key"]


def _ensure_storage_sync() -> None:
    client = _client()
    try:
        client.create_container(settings.storage_container)
    except ResourceExistsError:
        pass
    # Let the web app PUT/GET blobs directly from the browser.
    client.set_service_properties(
        cors=[
            CorsRule(
                allowed_origins=settings.allowed_origins,
                allowed_methods=["GET", "HEAD", "PUT", "OPTIONS"],
                allowed_headers=["*"],
                exposed_headers=["*"],
                max_age_in_seconds=3600,
            )
        ]
    )


async def ensure_storage() -> None:
    """Azurite only. Deployed, the container and the CORS rule are part of the infrastructure
    (infra/modules/storage.bicep), and the app's identity may only read and write blobs."""
    if settings.storage_account_url:
        return
    await asyncio.to_thread(_ensure_storage_sync)


def _sas(blob_path: str, permission: BlobSasPermissions, **extra) -> str:
    client = _client()
    now = datetime.now(UTC)
    if settings.storage_account_url:
        signing = {"user_delegation_key": _delegation_key(client, now)}
    else:
        signing = {"account_key": client.credential.account_key}
    return generate_blob_sas(
        account_name=client.account_name,
        container_name=settings.storage_container,
        blob_name=blob_path,
        permission=permission,
        expiry=now + timedelta(minutes=settings.sas_ttl_minutes),
        **signing,
        **extra,
    )


def _public_url(blob_path: str, sas: str) -> str:
    base = settings.blob_public_endpoint.rstrip("/")
    return f"{base}/{settings.storage_container}/{quote(blob_path)}?{sas}"


def upload_url(blob_path: str) -> str:
    """PUT the file to this URL with header `x-ms-blob-type: BlockBlob`."""
    return _public_url(blob_path, _sas(blob_path, BlobSasPermissions(create=True, write=True)))


def download_url(blob_path: str, filename: str, mime: str) -> str:
    disposition = f"attachment; filename*=UTF-8''{quote(filename)}"
    sas = _sas(
        blob_path,
        BlobSasPermissions(read=True),
        content_disposition=disposition,
        content_type=mime,
    )
    return _public_url(blob_path, sas)


# ------------------------------------------------------------------ server-side reads and writes
# For files the API or worker handles itself (e.g. a large CSV waiting for an import job).
def _blob(blob_path: str):
    return _client().get_blob_client(settings.storage_container, blob_path)


async def put_bytes(blob_path: str, data: bytes) -> None:
    await asyncio.to_thread(lambda: _blob(blob_path).upload_blob(data, overwrite=True))


async def get_bytes(blob_path: str) -> bytes:
    return await asyncio.to_thread(lambda: _blob(blob_path).download_blob().readall())


async def delete_blob(blob_path: str) -> None:
    def _delete() -> None:
        try:
            _blob(blob_path).delete_blob()
        except Exception:  # already gone is fine
            log.info("Blob %s was already deleted", blob_path)

    await asyncio.to_thread(_delete)
