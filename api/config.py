"""Configuration for the Nirmaan FastAPI backend."""

import os
from pathlib import Path
from dotenv import load_dotenv

API_DIR = Path(__file__).resolve().parent
BACKEND_ROOT = API_DIR.parent

if os.environ.get("NIRMAAN_DISABLE_DOTENV") != "1":
    load_dotenv(BACKEND_ROOT / ".env.local", override=False)
    load_dotenv(BACKEND_ROOT / ".env", override=False)

_default_db = API_DIR / "nirmaan.sqlite"
_default_uploads = API_DIR / "uploads"


def get_database_url() -> str:
    url = os.environ.get("DATABASE_URL") or os.environ.get("POSTGRES_URL") or ""
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    return url.strip()


def is_postgres() -> bool:
    return bool(get_database_url())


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
# Vercel serverless request payloads cap at ~4.5MB; locally allow 10MB.
MAX_ATTACHMENT_BYTES = (4 * 1024 * 1024) if os.environ.get("VERCEL") else (10 * 1024 * 1024)

AUTH_USERNAME = os.environ.get("NIRMAAN_USERNAME", "user")
AUTH_PASSWORD = os.environ.get("NIRMAAN_PASSWORD", "password")
SECRET_KEY = os.environ.get("NIRMAAN_SECRET_KEY", "nirmaan-dev-secret-change-in-production")
TOKEN_TTL_SECONDS = int(os.environ.get("NIRMAAN_TOKEN_TTL_SECONDS", str(60 * 60 * 24 * 7)))
