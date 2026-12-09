"""Blob storage: Azurite locally, Azure Blob Storage later (same SDK, different connection string).

The browser uploads and downloads directly with short-lived SAS links, so file bytes never
pass through the API.
"""

import asyncio
import logging
from datetime import UTC, datetime, timedelta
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
    return BlobServiceClient.from_connection_string(settings.storage_connection_string)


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
    await asyncio.to_thread(_ensure_storage_sync)


def _sas(blob_path: str, permission: BlobSasPermissions, **extra) -> str:
    credential = _client().credential
    return generate_blob_sas(
        account_name=credential.account_name,
        container_name=settings.storage_container,
        blob_name=blob_path,
        account_key=credential.account_key,
        permission=permission,
        expiry=datetime.now(UTC) + timedelta(minutes=settings.sas_ttl_minutes),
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
