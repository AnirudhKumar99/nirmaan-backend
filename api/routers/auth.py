"""Authentication and user registration routes."""

import sqlite3
from fastapi import APIRouter, Depends, HTTPException, status

from ..database import get_db
from ..schemas import LoginRequest, RegisterRequest
from ..security import create_access_token, get_current_user, hash_password, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _user_response(row: sqlite3.Row | dict) -> dict:
    return {
        "id": row["id"],
        "username": row["username"],
        "full_name": row["full_name"] or "",
    }


@router.post("/register", status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, conn: sqlite3.Connection = Depends(get_db)) -> dict:
    existing = conn.execute(
        "SELECT id FROM users WHERE username = ?",
        (payload.username,),
    ).fetchone()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Username is already taken.",
        )

    pw_hash = hash_password(payload.password)
    full_name = payload.full_name.strip() or payload.username
    cursor = conn.execute(
        "INSERT INTO users (username, full_name, password_hash) VALUES (?, ?, ?)",
        (payload.username, full_name, pw_hash),
    )
    user_row = conn.execute(
        "SELECT id, username, full_name FROM users WHERE id = ?",
        (cursor.lastrowid,),
    ).fetchone()
    token = create_access_token(user_row["id"], user_row["username"])
    return {
        "authenticated": True,
        "access_token": token,
        "token_type": "bearer",
        "user": _user_response(user_row),
    }


@router.post("/login")
def login(payload: LoginRequest, conn: sqlite3.Connection = Depends(get_db)) -> dict:
    username = payload.username.strip()
    user_row = conn.execute(
        "SELECT id, username, full_name, password_hash FROM users WHERE username = ?",
        (username,),
    ).fetchone()
    if user_row is None or not verify_password(payload.password, user_row["password_hash"]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password.",
        )
    token = create_access_token(user_row["id"], user_row["username"])
    return {
        "authenticated": True,
        "access_token": token,
        "token_type": "bearer",
        "user": _user_response(user_row),
    }


@router.get("/me")
def get_me(current_user: dict = Depends(get_current_user)) -> dict:
    return _user_response(current_user)
