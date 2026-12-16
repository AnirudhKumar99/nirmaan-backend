"""Business affiliates and banking details routes scoped per user profile."""

import sqlite3
from fastapi import APIRouter, Depends, HTTPException, status

from ..database import get_db
from ..schemas import AffiliatePayload
from ..security import get_current_user

router = APIRouter(prefix="/api/affiliates", tags=["affiliates"])


def _attach_bank_accounts(conn: sqlite3.Connection, affiliate_rows: list[sqlite3.Row]) -> list[dict]:
    if not affiliate_rows:
        return []
    affiliates = {row["id"]: {**dict(row), "bank_accounts": []} for row in affiliate_rows}
    placeholders = ",".join("?" for _ in affiliates)
    bank_rows = conn.execute(
        f"SELECT * FROM affiliate_bank_accounts WHERE affiliate_id IN ({placeholders}) ORDER BY id ASC",
        tuple(affiliates.keys()),
    ).fetchall()
    for bank in bank_rows:
        affiliates[bank["affiliate_id"]]["bank_accounts"].append(dict(bank))
    return list(affiliates.values())


def _get_affiliate_or_404(conn: sqlite3.Connection, affiliate_id: int, user_id: int) -> dict:
    row = conn.execute(
        "SELECT * FROM affiliates WHERE id = ? AND user_id = ?",
        (affiliate_id, user_id),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Affiliate not found.")
    return _attach_bank_accounts(conn, [row])[0]


def _replace_bank_accounts(
    conn: sqlite3.Connection,
    affiliate_id: int,
    bank_accounts: list,
) -> None:
    conn.execute("DELETE FROM affiliate_bank_accounts WHERE affiliate_id = ?", (affiliate_id,))
    for bank in bank_accounts:
        conn.execute(
            """
            INSERT INTO affiliate_bank_accounts (affiliate_id, bank_name, account_number, ifsc_code)
            VALUES (?, ?, ?, ?)
            """,
            (
                affiliate_id,
                bank.bank_name.strip(),
                bank.account_number.strip(),
                bank.ifsc_code.strip(),
            ),
        )


@router.get("")
def list_affiliates(
    current_user: dict = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM affiliates WHERE user_id = ? ORDER BY name ASC",
        (current_user["id"],),
    ).fetchall()
    return _attach_bank_accounts(conn, rows)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_affiliate(
    payload: AffiliatePayload,
    current_user: dict = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    cursor = conn.execute(
        """
        INSERT INTO affiliates (user_id, name, shop_name, service, type, phone, upi_id)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            current_user["id"],
            payload.name.strip(),
            payload.shop_name.strip(),
            payload.service.strip(),
            payload.type,
            payload.phone.strip(),
            payload.upi_id.strip(),
        ),
    )
    affiliate_id = cursor.lastrowid
    _replace_bank_accounts(conn, affiliate_id, payload.bank_accounts)
    return _get_affiliate_or_404(conn, affiliate_id, current_user["id"])


@router.put("/{affiliate_id}")
def update_affiliate(
    affiliate_id: int,
    payload: AffiliatePayload,
    current_user: dict = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> dict:
    user_id = current_user["id"]
    _get_affiliate_or_404(conn, affiliate_id, user_id)
    conn.execute(
        """
        UPDATE affiliates
        SET name = ?, shop_name = ?, service = ?, type = ?, phone = ?, upi_id = ?
        WHERE id = ? AND user_id = ?
        """,
        (
            payload.name.strip(),
            payload.shop_name.strip(),
            payload.service.strip(),
            payload.type,
            payload.phone.strip(),
            payload.upi_id.strip(),
            affiliate_id,
            user_id,
        ),
    )
    _replace_bank_accounts(conn, affiliate_id, payload.bank_accounts)
    return _get_affiliate_or_404(conn, affiliate_id, user_id)


@router.delete("/{affiliate_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_affiliate(
    affiliate_id: int,
    current_user: dict = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> None:
    user_id = current_user["id"]
    _get_affiliate_or_404(conn, affiliate_id, user_id)
    conn.execute("DELETE FROM affiliates WHERE id = ? AND user_id = ?", (affiliate_id, user_id))


@router.get("/{affiliate_id}/transactions")
def list_affiliate_transactions(
    affiliate_id: int,
    current_user: dict = Depends(get_current_user),
    conn: sqlite3.Connection = Depends(get_db),
) -> list[dict]:
    user_id = current_user["id"]
    affiliate = _get_affiliate_or_404(conn, affiliate_id, user_id)
    rows = conn.execute(
        """
        SELECT
            t.*,
            p.name AS project_name,
            p.owner_name AS project_owner
        FROM transactions t
        JOIN projects p ON p.id = t.project_id
        WHERE t.name = ? AND t.user_id = ?
        ORDER BY t.date DESC, t.id DESC
        """,
        (affiliate["name"], user_id),
    ).fetchall()
    return [dict(r) for r in rows]
