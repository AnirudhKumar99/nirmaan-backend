"""Project file attachment upload, download, and deletion routes scoped per user profile."""

from pathlib import Path
import sqlite3
import uuid
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from fastapi.responses import FileResponse

from ..config import MAX_ATTACHMENT_BYTES, MAX_ATTACHMENTS_PER_PROJECT, get_upload_dir
from ..database import get_db
from ..security import get_current_user

router = APIRouter(prefix="/api", tags=["attachments"])


def _ensure_project_exists(conn: sqlite3.Connection, project_id: int, user_id: int) -> None:
    row = conn.execute(
        "SELECT id FROM projects WHERE id = ? AND user_id = ?",
        (project_id, user_id),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")


@router.get("/projects/{project_id}/attachments")
def list_attachments(
    project_id: int,
    current_user: dict = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> list[dict]:
    user_id = current_user["id"]
    _ensure_project_exists(conn, project_id, user_id)
    rows = conn.execute(
        """
        SELECT id, project_id, original_filename, content_type, size_bytes, created_at
        FROM attachments
        WHERE project_id = ? AND user_id = ?
        ORDER BY id DESC
        """,
        (project_id, user_id),
    ).fetchall()
    return [dict(r) for r in rows]


@router.post("/projects/{project_id}/attachments", status_code=status.HTTP_201_CREATED)
async def upload_attachment(
    project_id: int,
    file: UploadFile = File(...),
    current_user: dict = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    user_id = current_user["id"]
    _ensure_project_exists(conn, project_id, user_id)

    count = conn.execute(
        "SELECT COUNT(*) AS cnt FROM attachments WHERE project_id = ? AND user_id = ?",
        (project_id, user_id),
    ).fetchone()["cnt"]
    if count >= MAX_ATTACHMENTS_PER_PROJECT:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Maximum {MAX_ATTACHMENTS_PER_PROJECT} attachments allowed per project.",
        )

    content = await file.read()
    if len(content) > MAX_ATTACHMENT_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="File size exceeds 10MB limit.",
        )

    original_name = Path(file.filename or "attachment").name
    suffix = Path(original_name).suffix
    stored_name = f"{uuid.uuid4().hex}{suffix}"
    target_path = get_upload_dir() / stored_name
    target_path.write_bytes(content)

    cursor = conn.execute(
        """
        INSERT INTO attachments (user_id, project_id, original_filename, stored_filename, content_type, size_bytes)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            user_id,
            project_id,
            original_name,
            stored_name,
            file.content_type or "application/octet-stream",
            len(content),
        ),
    )
    row = conn.execute(
        "SELECT id, project_id, original_filename, content_type, size_bytes, created_at FROM attachments WHERE id = ?",
        (cursor.lastrowid,),
    ).fetchone()
    return dict(row)


@router.get("/attachments/{attachment_id}/download")
def download_attachment(
    attachment_id: int,
    current_user: dict = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> FileResponse:
    row = conn.execute(
        "SELECT * FROM attachments WHERE id = ? AND user_id = ?",
        (attachment_id, current_user["id"]),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Attachment not found.")

    file_path = get_upload_dir() / row["stored_filename"]
    if not file_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Attachment file missing.")

    return FileResponse(
        path=file_path,
        filename=row["original_filename"],
        media_type=row["content_type"] or "application/octet-stream",
    )


@router.delete("/attachments/{attachment_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_attachment(
    attachment_id: int,
    current_user: dict = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> None:
    row = conn.execute(
        "SELECT * FROM attachments WHERE id = ? AND user_id = ?",
        (attachment_id, current_user["id"]),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Attachment not found.")

    file_path = get_upload_dir() / row["stored_filename"]
    if file_path.exists():
        file_path.unlink()
    conn.execute("DELETE FROM attachments WHERE id = ? AND user_id = ?", (attachment_id, current_user["id"]))
