"""Project transaction ledger routes scoped per user profile."""

import sqlite3
from fastapi import APIRouter, Depends, HTTPException, status

from ..database import get_db
from ..schemas import TransactionCreate, TransactionUpdate
from ..security import get_current_user

router = APIRouter(prefix="/api/projects/{project_id}/transactions", tags=["transactions"])


def _ensure_project_exists(conn: sqlite3.Connection, project_id: int, user_id: int) -> None:
    row = conn.execute(
        "SELECT id FROM projects WHERE id = ? AND user_id = ?",
        (project_id, user_id),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")


def _fetch_transaction(
    conn: sqlite3.Connection,
    project_id: int,
    tx_id: int,
    user_id: int,
) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM transactions WHERE id = ? AND project_id = ? AND user_id = ?",
        (tx_id, project_id, user_id),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transaction not found.")
    return row


@router.get("")
def list_transactions(
    project_id: int,
    current_user: dict = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> list[dict]:
    _ensure_project_exists(conn, project_id, current_user["id"])
    rows = conn.execute(
        """
        SELECT t.*, p.name AS partner_name
        FROM transactions t
        LEFT JOIN transactions p ON p.id = t.partner_id
        WHERE t.project_id = ? AND t.user_id = ?
        ORDER BY t.date DESC, t.id DESC
        """,
        (project_id, current_user["id"]),
    ).fetchall()
    return [dict(r) for r in rows]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_transaction(
    project_id: int,
    payload: TransactionCreate,
    current_user: dict = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    user_id = current_user["id"]
    _ensure_project_exists(conn, project_id, user_id)
    abs_amount = abs(payload.amount)

    if payload.type == "direct":
        paid_by = (payload.paid_by or "").strip()
        paid_to = (payload.paid_to or "").strip()
        if not paid_by or not paid_to:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Direct transactions require both paidBy and paidTo.",
            )
        cur_in = conn.execute(
            """
            INSERT INTO transactions (user_id, project_id, type, name, description, amount, date, mode)
            VALUES (?, ?, 'direct', ?, ?, ?, ?, ?)
            """,
            (user_id, project_id, paid_by, payload.description.strip(), abs_amount, payload.date, payload.mode),
        )
        in_id = cur_in.lastrowid
        cur_out = conn.execute(
            """
            INSERT INTO transactions (user_id, project_id, type, name, description, amount, date, mode, partner_id)
            VALUES (?, ?, 'direct', ?, ?, ?, ?, ?, ?)
            """,
            (user_id, project_id, paid_to, payload.description.strip(), -abs_amount, payload.date, payload.mode, in_id),
        )
        out_id = cur_out.lastrowid
        conn.execute("UPDATE transactions SET partner_id = ? WHERE id = ?", (out_id, in_id))
        row = conn.execute(
            """
            SELECT t.*, p.name AS partner_name
            FROM transactions t
            LEFT JOIN transactions p ON p.id = t.partner_id
            WHERE t.id = ?
            """,
            (in_id,),
        ).fetchone()
        return dict(row)

    name = (payload.name or "").strip()
    if not name:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Transaction name is required.",
        )
    cur = conn.execute(
        """
        INSERT INTO transactions (user_id, project_id, type, name, description, amount, date, mode)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (user_id, project_id, payload.type, name, payload.description.strip(), abs_amount, payload.date, payload.mode),
    )
    row = conn.execute("SELECT *, NULL AS partner_name FROM transactions WHERE id = ?", (cur.lastrowid,)).fetchone()
    return dict(row)


@router.put("/{tx_id}")
def update_transaction(
    project_id: int,
    tx_id: int,
    payload: TransactionUpdate,
    current_user: dict = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    user_id = current_user["id"]
    existing = _fetch_transaction(conn, project_id, tx_id, user_id)
    old_partner_id = existing["partner_id"]
    abs_amount = abs(payload.amount)

    if payload.type == "direct":
        paid_by = (payload.paid_by or payload.name or "").strip()
        paid_to = (payload.paid_to or "").strip()
        if not paid_by or not paid_to:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Direct transactions require both paidBy and paidTo.",
            )

        if old_partner_id:
            conn.execute(
                """
                UPDATE transactions
                SET type = 'direct', name = ?, description = ?, amount = ?, date = ?, mode = ?, partner_id = ?
                WHERE id = ? AND project_id = ? AND user_id = ?
                """,
                (paid_by, payload.description.strip(), abs_amount, payload.date, payload.mode, old_partner_id, tx_id, project_id, user_id),
            )
            conn.execute(
                """
                UPDATE transactions
                SET type = 'direct', name = ?, description = ?, amount = ?, date = ?, mode = ?, partner_id = ?
                WHERE id = ? AND project_id = ? AND user_id = ?
                """,
                (paid_to, payload.description.strip(), -abs_amount, payload.date, payload.mode, tx_id, old_partner_id, project_id, user_id),
            )
        else:
            cur_partner = conn.execute(
                """
                INSERT INTO transactions (user_id, project_id, type, name, description, amount, date, mode, partner_id)
                VALUES (?, ?, 'direct', ?, ?, ?, ?, ?, ?)
                """,
                (user_id, project_id, paid_to, payload.description.strip(), -abs_amount, payload.date, payload.mode, tx_id),
            )
            new_partner_id = cur_partner.lastrowid
            conn.execute(
                """
                UPDATE transactions
                SET type = 'direct', name = ?, description = ?, amount = ?, date = ?, mode = ?, partner_id = ?
                WHERE id = ? AND project_id = ? AND user_id = ?
                """,
                (paid_by, payload.description.strip(), abs_amount, payload.date, payload.mode, new_partner_id, tx_id, project_id, user_id),
            )
    else:
        name = (payload.name or "").strip()
        if not name:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Transaction name is required.",
            )
        conn.execute(
            """
            UPDATE transactions
            SET type = ?, name = ?, description = ?, amount = ?, date = ?, mode = ?, partner_id = NULL
            WHERE id = ? AND project_id = ? AND user_id = ?
            """,
            (payload.type, name, payload.description.strip(), abs_amount, payload.date, payload.mode, tx_id, project_id, user_id),
        )
        if old_partner_id:
            conn.execute(
                "DELETE FROM transactions WHERE id = ? AND project_id = ? AND user_id = ?",
                (old_partner_id, project_id, user_id),
            )

    row = conn.execute(
        """
        SELECT t.*, p.name AS partner_name
        FROM transactions t
        LEFT JOIN transactions p ON p.id = t.partner_id
        WHERE t.id = ?
        """,
        (tx_id,),
    ).fetchone()
    return dict(row)


@router.delete("/{tx_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_transaction(
    project_id: int,
    tx_id: int,
    current_user: dict = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> None:
    user_id = current_user["id"]
    existing = _fetch_transaction(conn, project_id, tx_id, user_id)
    partner_id = existing["partner_id"]
    conn.execute("UPDATE transactions SET partner_id = NULL WHERE id = ? AND user_id = ?", (tx_id, user_id))
    if partner_id:
        conn.execute("UPDATE transactions SET partner_id = NULL WHERE id = ? AND user_id = ?", (partner_id, user_id))
        conn.execute("DELETE FROM transactions WHERE id = ? AND project_id = ? AND user_id = ?", (partner_id, project_id, user_id))
    conn.execute("DELETE FROM transactions WHERE id = ? AND project_id = ? AND user_id = ?", (tx_id, project_id, user_id))
