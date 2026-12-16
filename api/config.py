"""Configuration for the Nirmaan FastAPI backend."""

import os
from pathlib import Path

API_DIR = Path(__file__).resolve().parent

_default_db = API_DIR / "nirmaan.sqlite"
_default_uploads = API_DIR / "uploads"


def get_db_path() -> Path:
    env_path = os.environ.get("NIRMAAN_DB_PATH")
    if env_path:
        return Path(env_path)
    if os.environ.get("VERCEL"):
        return Path("/tmp/nirmaan.sqlite")
    return _default_db


def get_upload_dir() -> Path:
    env_dir = os.environ.get("NIRMAAN_UPLOAD_DIR")
    if env_dir:
        path = Path(env_dir)
    elif os.environ.get("VERCEL"):
        path = Path("/tmp/nirmaan_uploads")
    else:
        path = _default_uploads
    path.mkdir(parents=True, exist_ok=True)
    return path


MAX_ATTACHMENTS_PER_PROJECT = 5
MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024  # 10 MB

AUTH_USERNAME = os.environ.get("NIRMAAN_USERNAME", "user")
AUTH_PASSWORD = os.environ.get("NIRMAAN_PASSWORD", "password")
SECRET_KEY = os.environ.get("NIRMAAN_SECRET_KEY", "nirmaan-dev-secret-change-in-production")
TOKEN_TTL_SECONDS = int(os.environ.get("NIRMAAN_TOKEN_TTL_SECONDS", str(60 * 60 * 24 * 7)))
