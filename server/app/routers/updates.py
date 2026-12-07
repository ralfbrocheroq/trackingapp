import json
import os
import re

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from app.database import DATA_DIR

router = APIRouter(prefix="/updates", tags=["updates"])

UPDATES_DIR = os.path.join(DATA_DIR, "updates")
MANIFEST_PATH = os.path.join(UPDATES_DIR, "manifest.json")
REQUIRED_KEYS = ("version", "file", "sha256", "signature")

# Only installers named like the ones publish_update.py builds can be downloaded.
INSTALLER_NAME = re.compile(r"^Watchtower-Setup-[0-9]+(\.[0-9]+){0,3}\.exe$")

os.makedirs(UPDATES_DIR, exist_ok=True)


@router.get("/latest")
def latest_update():
    """
    Public on purpose: clients verify the SHA-256 and an Ed25519 signature
    against a public key embedded in the app, so an attacker who can reach this
    route still cannot get a malicious installer accepted.
    """
    if not os.path.isfile(MANIFEST_PATH):
        raise HTTPException(404, "No update published")

    try:
        with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
            manifest = json.load(f)
    except (OSError, ValueError):
        raise HTTPException(500, "Update manifest is unreadable")

    if not isinstance(manifest, dict) or any(not manifest.get(k) for k in REQUIRED_KEYS):
        raise HTTPException(500, "Update manifest is incomplete")

    # Return exactly the four keys, nothing else from the file.
    return {k: manifest[k] for k in REQUIRED_KEYS}


@router.get("/download/{file}")
def download_update(file: str):
    if not INSTALLER_NAME.match(file):
        raise HTTPException(404, "Not found")

    full_path = os.path.join(UPDATES_DIR, file)
    # Belt and braces: the resolved path must still be inside the updates folder.
    if os.path.dirname(os.path.realpath(full_path)) != os.path.realpath(UPDATES_DIR):
        raise HTTPException(404, "Not found")
    if not os.path.isfile(full_path):
        raise HTTPException(404, "Not found")

    return FileResponse(full_path, media_type="application/octet-stream", filename=file)