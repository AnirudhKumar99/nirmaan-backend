# Nirmaan Backend API

Lean Python FastAPI backend for Nirmaan Construction Financials with multi-user registration, scrypt password hashing, per-user data isolation, and dual database support:
- **Local:** SQLite (`api/nirmaan.sqlite`)
- **Production (Vercel + Neon):** PostgreSQL via `DATABASE_URL`

## Setup & Run Locally

```bash
uv venv .venv
source .venv/bin/activate
uv pip install -r requirements.txt
uvicorn api.main:app --host 127.0.0.1 --port 5000 --reload
```

## Deploy on Vercel with Neon Postgres

1. Create a free PostgreSQL database on [Neon](https://neon.tech) and copy the connection string (`DATABASE_URL`).
2. Import `AnirudhKumar99/nirmaan-backend` on Vercel.
3. Add environment variables in Vercel Project Settings:
   - `DATABASE_URL` = your Neon connection string (`postgresql://...?sslmode=require`)
   - `NIRMAAN_SECRET_KEY` = strong random secret

## Tests

```bash
.venv/bin/pytest api/tests -v
```
