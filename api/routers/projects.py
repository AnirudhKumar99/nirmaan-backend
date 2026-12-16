"""Project and portfolio statistics routes scoped per user profile."""

import sqlite3
from fastapi import APIRouter, Depends, HTTPException, status

from ..config import get_upload_dir
from ..database import get_db
from ..schemas import ProjectCreate, ProjectUpdate, StageUpdate
from ..security import get_current_user

router = APIRouter(prefix="/api", tags=["projects"])

PROJECT_WITH_TOTALS_SQL = """
SELECT
    p.*,
    COALESCE(SUM(
        CASE WHEN t.type = 'receivable' OR (t.type = 'direct' AND t.amount > 0)
        THEN t.amount ELSE 0 END
    ), 0) AS total_receivables,
    COALESCE(SUM(
        CASE WHEN t.type = 'payment' OR (t.type = 'direct' AND t.amount < 0)
        THEN ABS(t.amount) ELSE 0 END
    ), 0) AS total_payments
FROM projects p
LEFT JOIN transactions t ON t.project_id = p.id AND t.user_id = p.user_id
"""


def _fetch_project_or_404(conn: sqlite3.Connection, project_id: int, user_id: int) -> dict:
    row = conn.execute(
        f"{PROJECT_WITH_TOTALS_SQL} WHERE p.id = ? AND p.user_id = ? GROUP BY p.id",
        (project_id, user_id),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")
    return dict(row)


@router.get("/stats")
def get_portfolio_stats(
    current_user: dict = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    row = conn.execute(
        """
        SELECT
            COALESCE(SUM(
                CASE WHEN type = 'receivable' OR (type = 'direct' AND amount > 0)
                THEN amount ELSE 0 END
            ), 0) AS total_receivables,
            COALESCE(SUM(
                CASE WHEN type = 'payment' OR (type = 'direct' AND amount < 0)
                THEN ABS(amount) ELSE 0 END
            ), 0) AS total_payments
        FROM transactions
        WHERE user_id = ?
        """,
        (current_user["id"],),
    ).fetchone()
    total_receivables = float(row["total_receivables"])
    total_payments = float(row["total_payments"])
    return {
        "total_receivables": total_receivables,
        "total_payments": total_payments,
        "net_balance": total_receivables - total_payments,
    }


@router.get("/projects")
def list_projects(
    current_user: dict = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> list[dict]:
    rows = conn.execute(
        f"{PROJECT_WITH_TOTALS_SQL} WHERE p.user_id = ? GROUP BY p.id ORDER BY p.id DESC",
        (current_user["id"],),
    ).fetchall()
    return [dict(r) for r in rows]


@router.post("/projects", status_code=status.HTTP_201_CREATED)
def create_project(
    payload: ProjectCreate,
    current_user: dict = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    cursor = conn.execute(
        """
        INSERT INTO projects (
            user_id, name, location, type, owner_name, owner_contact,
            description, initial_budget, current_stage
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            current_user["id"],
            payload.name.strip(),
            payload.location.strip(),
            payload.type.strip(),
            payload.owner_name.strip(),
            payload.owner_contact.strip(),
            payload.description.strip(),
            payload.initial_budget,
            payload.current_stage,
        ),
    )
    return _fetch_project_or_404(conn, cursor.lastrowid, current_user["id"])


@router.get("/projects/{project_id}")
def get_project(
    project_id: int,
    current_user: dict = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    return _fetch_project_or_404(conn, project_id, current_user["id"])


@router.put("/projects/{project_id}")
def update_project(
    project_id: int,
    payload: ProjectUpdate,
    current_user: dict = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    _fetch_project_or_404(conn, project_id, current_user["id"])
    conn.execute(
        """
        UPDATE projects
        SET name = ?, location = ?, type = ?, owner_name = ?,
            owner_contact = ?, description = ?, initial_budget = ?, current_stage = ?
        WHERE id = ? AND user_id = ?
        """,
        (
            payload.name.strip(),
            payload.location.strip(),
            payload.type.strip(),
            payload.owner_name.strip(),
            payload.owner_contact.strip(),
            payload.description.strip(),
            payload.initial_budget,
            payload.current_stage,
            project_id,
            current_user["id"],
        ),
    )
    return _fetch_project_or_404(conn, project_id, current_user["id"])


@router.patch("/projects/{project_id}/stage")
def update_project_stage(
    project_id: int,
    payload: StageUpdate,
    current_user: dict = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    _fetch_project_or_404(conn, project_id, current_user["id"])
    conn.execute(
        "UPDATE projects SET current_stage = ? WHERE id = ? AND user_id = ?",
        (payload.current_stage, project_id, current_user["id"]),
    )
    return _fetch_project_or_404(conn, project_id, current_user["id"])


@router.delete("/projects/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(
    project_id: int,
    current_user: dict = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> None:
    _fetch_project_or_404(conn, project_id, current_user["id"])
    attachments = conn.execute(
        "SELECT stored_filename FROM attachments WHERE project_id = ? AND user_id = ?",
        (project_id, current_user["id"]),
    ).fetchall()
    upload_dir = get_upload_dir()
    for att in attachments:
        file_path = upload_dir / att["stored_filename"]
        if file_path.exists():
            file_path.unlink()
    conn.execute("DELETE FROM projects WHERE id = ? AND user_id = ?", (project_id, current_user["id"]))
