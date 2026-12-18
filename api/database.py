"""Dual-backend (SQLite local / Neon PostgreSQL) database layer."""

from contextlib import contextmanager
import hashlib
import os
import re
import sqlite3
import threading
from typing import Any, Iterator, Optional, Sequence

from .config import AUTH_PASSWORD, AUTH_USERNAME, get_database_url, get_db_path, is_postgres

SQLITE_SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    full_name TEXT NOT NULL DEFAULT '',
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_users_username_lower ON users (LOWER(username));

CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    location TEXT NOT NULL,
    type TEXT NOT NULL DEFAULT 'Commercial',
    owner_name TEXT NOT NULL,
    owner_contact TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    initial_budget REAL NOT NULL DEFAULT 0,
    current_stage INTEGER NOT NULL DEFAULT 0 CHECK (current_stage BETWEEN 0 AND 5),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_projects_user_id ON projects(user_id);

CREATE TABLE IF NOT EXISTS transactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    type TEXT NOT NULL CHECK (type IN ('receivable', 'payment', 'direct')),
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    amount REAL NOT NULL,
    date TEXT NOT NULL,
    mode TEXT NOT NULL DEFAULT 'Bank Transfer',
    partner_id INTEGER REFERENCES transactions(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_transactions_user_id ON transactions(user_id);
CREATE INDEX IF NOT EXISTS idx_transactions_project_id ON transactions(project_id);
CREATE INDEX IF NOT EXISTS idx_transactions_name ON transactions(name);

CREATE TABLE IF NOT EXISTS affiliates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    shop_name TEXT NOT NULL DEFAULT '',
    service TEXT NOT NULL DEFAULT '',
    type TEXT NOT NULL CHECK (type IN ('Vendor', 'Owner')),
    phone TEXT NOT NULL DEFAULT '',
    upi_id TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_affiliates_user_id ON affiliates(user_id);

CREATE TABLE IF NOT EXISTS affiliate_bank_accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    affiliate_id INTEGER NOT NULL REFERENCES affiliates(id) ON DELETE CASCADE,
    bank_name TEXT NOT NULL,
    account_number TEXT NOT NULL,
    ifsc_code TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_bank_affiliate_id ON affiliate_bank_accounts(affiliate_id);

CREATE TABLE IF NOT EXISTS attachments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    original_filename TEXT NOT NULL,
    stored_filename TEXT NOT NULL DEFAULT '',
    content_type TEXT NOT NULL DEFAULT 'application/octet-stream',
    size_bytes INTEGER NOT NULL DEFAULT 0,
    file_data BLOB,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_attachments_user_id ON attachments(user_id);
CREATE INDEX IF NOT EXISTS idx_attachments_project_id ON attachments(project_id);
"""

POSTGRES_SCHEMA_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS users (
        id SERIAL PRIMARY KEY,
        username TEXT NOT NULL,
        full_name TEXT NOT NULL DEFAULT '',
        password_hash TEXT NOT NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
    """,
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_username_lower ON users (LOWER(username))",
    """
    CREATE TABLE IF NOT EXISTS projects (
        id SERIAL PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        name TEXT NOT NULL,
        location TEXT NOT NULL,
        type TEXT NOT NULL DEFAULT 'Commercial',
        owner_name TEXT NOT NULL,
        owner_contact TEXT NOT NULL DEFAULT '',
        description TEXT NOT NULL DEFAULT '',
        initial_budget DOUBLE PRECISION NOT NULL DEFAULT 0,
        current_stage INTEGER NOT NULL DEFAULT 0 CHECK (current_stage BETWEEN 0 AND 5),
        created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_projects_user_id ON projects(user_id)",
    """
    CREATE TABLE IF NOT EXISTS transactions (
        id SERIAL PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        type TEXT NOT NULL CHECK (type IN ('receivable', 'payment', 'direct')),
        name TEXT NOT NULL,
        description TEXT NOT NULL DEFAULT '',
        amount DOUBLE PRECISION NOT NULL,
        date TEXT NOT NULL,
        mode TEXT NOT NULL DEFAULT 'Bank Transfer',
        partner_id INTEGER REFERENCES transactions(id) ON DELETE SET NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_transactions_user_id ON transactions(user_id)",
    "CREATE INDEX IF NOT EXISTS idx_transactions_project_id ON transactions(project_id)",
    "CREATE INDEX IF NOT EXISTS idx_transactions_name ON transactions(name)",
    """
    CREATE TABLE IF NOT EXISTS affiliates (
        id SERIAL PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        name TEXT NOT NULL,
        shop_name TEXT NOT NULL DEFAULT '',
        service TEXT NOT NULL DEFAULT '',
        type TEXT NOT NULL CHECK (type IN ('Vendor', 'Owner')),
        phone TEXT NOT NULL DEFAULT '',
        upi_id TEXT NOT NULL DEFAULT '',
        created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_affiliates_user_id ON affiliates(user_id)",
    """
    CREATE TABLE IF NOT EXISTS affiliate_bank_accounts (
        id SERIAL PRIMARY KEY,
        affiliate_id INTEGER NOT NULL REFERENCES affiliates(id) ON DELETE CASCADE,
        bank_name TEXT NOT NULL,
        account_number TEXT NOT NULL,
        ifsc_code TEXT NOT NULL DEFAULT ''
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_bank_affiliate_id ON affiliate_bank_accounts(affiliate_id)",
    """
    CREATE TABLE IF NOT EXISTS attachments (
        id SERIAL PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        original_filename TEXT NOT NULL,
        stored_filename TEXT NOT NULL DEFAULT '',
        content_type TEXT NOT NULL DEFAULT 'application/octet-stream',
        size_bytes INTEGER NOT NULL DEFAULT 0,
        file_data BYTEA,
        created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_attachments_user_id ON attachments(user_id)",
    "CREATE INDEX IF NOT EXISTS idx_attachments_project_id ON attachments(project_id)",
]

_PLACEHOLDER_PATTERN = re.compile(r"\?")


def _adapt_sql_for_postgres(sql: str) -> str:
    """Convert SQLite `?` placeholders to `%s` and append RETURNING id on INSERTs."""
    adapted = _PLACEHOLDER_PATTERN.sub("%s", sql).strip()
    upper = adapted.lstrip().upper()
    if upper.startswith("INSERT ") and "RETURNING " not in upper:
        adapted = adapted.rstrip(";") + " RETURNING id"
    return adapted


class DBCursor:
    """Unified cursor wrapper supporting `.fetchone()`, `.fetchall()`, and `.lastrowid`."""

    def __init__(self, cursor: Any, lastrowid: Optional[int] = None) -> None:
        self._cursor = cursor
        self.lastrowid = lastrowid if lastrowid is not None else getattr(cursor, "lastrowid", None)

    def fetchone(self) -> Any:
        return self._cursor.fetchone()

    def fetchall(self) -> list[Any]:
        return self._cursor.fetchall()


class DBConnection:
    """Unified connection wrapper over sqlite3 or psycopg."""

    def __init__(self, raw_conn: Any, postgres: bool) -> None:
        self._conn = raw_conn
        self.is_postgres = postgres

    def execute(self, sql: str, params: Sequence[Any] = ()) -> DBCursor:
        if not self.is_postgres:
            cur = self._conn.execute(sql, params)
            return DBCursor(cur, cur.lastrowid)

        pg_sql = _adapt_sql_for_postgres(sql)
        cur = self._conn.execute(pg_sql, tuple(params))
        last_id: Optional[int] = None
        if pg_sql.lstrip().upper().startswith("INSERT ") and cur.description is not None:
            row = cur.fetchone()
            if row is not None:
                last_id = int(row["id"])
        return DBCursor(cur, last_id)


def _hash_password_inline(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1)
    return f"{salt.hex()}:{digest.hex()}"


def _column_exists(conn: sqlite3.Connection, table: str, column: str) -> bool:
    cols = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return any(col[1] == column for col in cols)


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table,),
    ).fetchone()
    return row is not None


def _ensure_default_user_sqlite(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT id FROM users ORDER BY id ASC LIMIT 1").fetchone()
    if row is not None:
        return int(row[0])
    cursor = conn.execute(
        "INSERT INTO users (username, full_name, password_hash) VALUES (?, ?, ?)",
        (AUTH_USERNAME, "Default User", _hash_password_inline(AUTH_PASSWORD)),
    )
    return int(cursor.lastrowid)


def _migrate_sqlite(conn: sqlite3.Connection) -> None:
    if _table_exists(conn, "attachments") and not _column_exists(conn, "attachments", "file_data"):
        conn.execute("ALTER TABLE attachments ADD COLUMN file_data BLOB")

    if not _table_exists(conn, "projects") or _column_exists(conn, "projects", "user_id"):
        return

    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE COLLATE NOCASE,
            full_name TEXT NOT NULL DEFAULT '',
            password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    default_uid = _ensure_default_user_sqlite(conn)

    for table in ("projects", "transactions", "affiliates", "attachments"):
        if _table_exists(conn, table) and not _column_exists(conn, table, "user_id"):
            conn.execute(
                f"ALTER TABLE {table} ADD COLUMN user_id INTEGER NOT NULL DEFAULT {default_uid} REFERENCES users(id) ON DELETE CASCADE"
            )


def _init_postgres() -> None:
    import psycopg
    from psycopg.rows import dict_row

    with psycopg.connect(get_database_url(), row_factory=dict_row, connect_timeout=15) as conn:
        for stmt in POSTGRES_SCHEMA_STATEMENTS:
            conn.execute(stmt)
        existing = conn.execute("SELECT id FROM users ORDER BY id ASC LIMIT 1").fetchone()
        if existing is None:
            conn.execute(
                "INSERT INTO users (username, full_name, password_hash) VALUES (%s, %s, %s)",
                (AUTH_USERNAME, "Default User", _hash_password_inline(AUTH_PASSWORD)),
            )
        conn.commit()


_init_lock = threading.Lock()
_initialized_target: Optional[str] = None


def init_db() -> None:
    global _initialized_target
    if is_postgres():
        _init_postgres()
        _initialized_target = get_database_url()
        return

    db_path = get_db_path()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as conn:
        _migrate_sqlite(conn)
        conn.executescript(SQLITE_SCHEMA_SQL)
        _ensure_default_user_sqlite(conn)
        conn.commit()
    _initialized_target = str(db_path)


def ensure_db_initialized() -> None:
    """Ensure schema & default user exist even if ASGI lifespan wasn't triggered."""
    current_target = get_database_url() if is_postgres() else str(get_db_path())
    if _initialized_target == current_target:
        return
    with _init_lock:
        if _initialized_target != current_target:
            init_db()


@contextmanager
def get_connection() -> Iterator[DBConnection]:
    ensure_db_initialized()

    if is_postgres():
        import psycopg
        from psycopg.rows import dict_row

        raw = psycopg.connect(get_database_url(), row_factory=dict_row, connect_timeout=15)
        conn = DBConnection(raw, postgres=True)
        try:
            yield conn
            raw.commit()
        except Exception:
            raw.rollback()
            raise
        finally:
            raw.close()
        return

    raw = sqlite3.connect(get_db_path(), check_same_thread=False)
    raw.row_factory = sqlite3.Row
    raw.execute("PRAGMA foreign_keys = ON;")
    conn = DBConnection(raw, postgres=False)
    try:
        yield conn
        raw.commit()
    except Exception:
        raw.rollback()
        raise
    finally:
        raw.close()


def get_db() -> Iterator[DBConnection]:
    """FastAPI dependency yielding a managed database connection."""
    with get_connection() as conn:
        yield conn
