# Nirmaan Backend API

Lean Python FastAPI + SQLite backend for Nirmaan Construction Financials with multi-user registration, scrypt password hashing, and per-user data isolation.

## Setup & Run

```bash
uv venv .venv
source .venv/bin/activate
uv pip install -r requirements.txt
uvicorn api.main:app --host 127.0.0.1 --port 5000 --reload
```

## Tests

```bash
.venv/bin/pytest api/tests -v
```
