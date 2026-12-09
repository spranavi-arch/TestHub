"""Browser extension (5C): which build of the extension this TestHub offers for download.

An unpacked extension never updates itself, so the side panel asks here and, when its own build
differs, tells the person to download the new one. Public: it reveals only a version and a hash.
"""

import json
from pathlib import Path

from fastapi import APIRouter, HTTPException

from app.config import settings

router = APIRouter(prefix="/extension", tags=["extension"])


@router.get("/latest")
def latest() -> dict:
    try:
        info = json.loads((Path(settings.extension_dir) / "version.json").read_text("utf-8"))
        version, build = str(info["version"]), str(info["build"])
    except (OSError, ValueError, KeyError, TypeError):
        raise HTTPException(404, "No extension build is offered here.") from None
    return {"version": version, "build": build, "download": "/extension/testhub-extension.zip"}
