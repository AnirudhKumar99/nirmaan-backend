"""End-to-end API tests for Nirmaan FastAPI + SQLite multi-profile backend."""

from pathlib import Path
import sys
from fastapi.testclient import TestClient
import pytest

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from api.database import _adapt_sql_for_postgres, init_db  # noqa: E402
from api.main import app  # noqa: E402


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    db_file = tmp_path / "test_nirmaan.sqlite"
    upload_dir = tmp_path / "uploads"
    monkeypatch.setenv("NIRMAAN_DISABLE_DOTENV", "1")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("POSTGRES_URL", raising=False)
    monkeypatch.setenv("NIRMAAN_DB_PATH", str(db_file))
    monkeypatch.setenv("NIRMAAN_UPLOAD_DIR", str(upload_dir))
    init_db()
    with TestClient(app) as test_client:
        yield test_client


def _register_and_headers(client: TestClient, username: str, password: str = "secret123", full_name: str = "") -> tuple[dict, str]:
    res = client.post(
        "/api/auth/register",
        json={"username": username, "password": password, "full_name": full_name or username},
    )
    assert res.status_code == 201
    token = res.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}, token


def test_health_register_and_login(client: TestClient) -> None:
    res = client.get("/api/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok"}

    # Unauthenticated access is blocked
    assert client.get("/api/projects").status_code == 401
    assert client.get("/api/stats").status_code == 401

    # Default seeded demo user works
    default_login = client.post("/api/auth/login", json={"username": "user", "password": "password"})
    assert default_login.status_code == 200
    assert default_login.json()["user"]["username"] == "user"

    # Register new user
    reg = client.post(
        "/api/auth/register",
        json={"username": "alice", "password": "password123", "full_name": "Alice Builder"},
    )
    assert reg.status_code == 201
    token = reg.json()["access_token"]
    assert reg.json()["user"]["full_name"] == "Alice Builder"

    # Duplicate username rejected (case-insensitive)
    dup = client.post(
        "/api/auth/register",
        json={"username": "ALICE", "password": "password123"},
    )
    assert dup.status_code == 409

    # Login with new user + /me
    login_res = client.post("/api/auth/login", json={"username": "alice", "password": "password123"})
    assert login_res.status_code == 200
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["username"] == "alice"

    bad_login = client.post("/api/auth/login", json={"username": "alice", "password": "wrong"})
    assert bad_login.status_code == 401


def test_projects_and_stats_crud(client: TestClient) -> None:
    headers, _ = _register_and_headers(client, "builder1")

    created = client.post(
        "/api/projects",
        headers=headers,
        json={
            "name": "Skyline Residency",
            "location": "Hyderabad",
            "type": "Residential",
            "owner_name": "Arjun Mehta",
            "owner_contact": "+91 9876543210 | arjun@example.com",
            "description": "4-floor residential complex",
            "initial_budget": 2500000,
            "current_stage": 1,
        },
    )
    assert created.status_code == 201
    project = created.json()
    pid = project["id"]
    assert project["name"] == "Skyline Residency"

    stage_res = client.patch(f"/api/projects/{pid}/stage", headers=headers, json={"current_stage": 3})
    assert stage_res.status_code == 200
    assert stage_res.json()["current_stage"] == 3

    edit_res = client.put(
        f"/api/projects/{pid}",
        headers=headers,
        json={
            "name": "Skyline Towers",
            "location": "Hyderabad",
            "type": "Commercial",
            "owner_name": "Arjun Mehta",
            "owner_contact": "+91 9876543210 | N/A",
            "description": "Updated scope",
            "initial_budget": 3000000,
            "current_stage": 3,
        },
    )
    assert edit_res.status_code == 200
    assert edit_res.json()["name"] == "Skyline Towers"

    del_res = client.delete(f"/api/projects/{pid}", headers=headers)
    assert del_res.status_code == 204
    assert client.get(f"/api/projects/{pid}", headers=headers).status_code == 404


def test_transactions_including_atomic_direct_pairs(client: TestClient) -> None:
    headers, _ = _register_and_headers(client, "builder2")
    project = client.post(
        "/api/projects",
        headers=headers,
        json={
            "name": "Bridge Site",
            "location": "Pune",
            "type": "Industrial",
            "owner_name": "Rohan Corp",
            "owner_contact": "9999999999 | N/A",
            "initial_budget": 1000000,
            "current_stage": 0,
        },
    ).json()
    pid = project["id"]

    r1 = client.post(
        f"/api/projects/{pid}/transactions",
        headers=headers,
        json={"type": "receivable", "name": "Rohan Corp", "amount": 50000, "date": "2026-12-01", "mode": "Bank Transfer"},
    )
    assert r1.status_code == 201

    p1 = client.post(
        f"/api/projects/{pid}/transactions",
        headers=headers,
        json={"type": "payment", "name": "Sai Cement", "amount": 20000, "date": "2026-12-02", "mode": "UPI"},
    )
    assert p1.status_code == 201

    d1 = client.post(
        f"/api/projects/{pid}/transactions",
        headers=headers,
        json={
            "type": "direct",
            "paidBy": "Rohan Corp",
            "paidTo": "Sai Cement",
            "description": "Direct steel settlement",
            "amount": 15000,
            "date": "2026-12-03",
            "mode": "Cheque",
        },
    )
    assert d1.status_code == 201
    direct_row = d1.json()
    assert direct_row["partner_id"] is not None
    assert direct_row["partner_name"] == "Sai Cement"

    txs = client.get(f"/api/projects/{pid}/transactions", headers=headers).json()
    assert len(txs) == 4

    stats = client.get("/api/stats", headers=headers).json()
    assert stats["total_receivables"] == 65000
    assert stats["total_payments"] == 35000
    assert stats["net_balance"] == 30000

    upd = client.put(
        f"/api/projects/{pid}/transactions/{direct_row['id']}",
        headers=headers,
        json={
            "type": "payment",
            "name": "Sai Cement",
            "description": "Converted to payment",
            "amount": 10000,
            "date": "2026-12-03",
            "mode": "UPI",
        },
    )
    assert upd.status_code == 200
    assert upd.json()["partner_id"] is None

    txs_after = client.get(f"/api/projects/{pid}/transactions", headers=headers).json()
    assert len(txs_after) == 3


def test_affiliates_attachments_and_profile_isolation(client: TestClient) -> None:
    alice_headers, alice_token = _register_and_headers(client, "alice_iso")
    bob_headers, bob_token = _register_and_headers(client, "bob_iso")

    aff = client.post(
        "/api/affiliates",
        headers=alice_headers,
        json={
            "name": "Sai Building Materials",
            "shop_name": "Sai Enterprises",
            "service": "Cement & Steel",
            "type": "Vendor",
            "phone": "+91 90000 11111",
            "upi_id": "sai@ybl",
            "bank_accounts": [{"bank_name": "HDFC", "account_number": "123456789", "ifsc_code": "HDFC0001"}],
        },
    )
    assert aff.status_code == 201
    aid = aff.json()["id"]

    project = client.post(
        "/api/projects",
        headers=alice_headers,
        json={
            "name": "Villa One",
            "location": "Goa",
            "type": "Residential",
            "owner_name": "Meera",
            "owner_contact": "8888888888 | N/A",
            "initial_budget": 500000,
            "current_stage": 0,
        },
    ).json()
    pid = project["id"]

    client.post(
        f"/api/projects/{pid}/transactions",
        headers=alice_headers,
        json={"type": "payment", "name": "Sai Building Materials", "amount": 8000, "date": "2026-12-05", "mode": "Cash"},
    )
    aff_txs = client.get(f"/api/affiliates/{aid}/transactions", headers=alice_headers).json()
    assert len(aff_txs) == 1

    upload = client.post(
        f"/api/projects/{pid}/attachments",
        headers=alice_headers,
        files={"file": ("blueprint.txt", b"hello blueprint", "text/plain")},
    )
    assert upload.status_code == 201
    att_id = upload.json()["id"]

    # Download works via query token for Alice
    dl = client.get(f"/api/attachments/{att_id}/download?token={alice_token}")
    assert dl.status_code == 200
    assert dl.content == b"hello blueprint"

    # Bob's profile is completely isolated from Alice's data
    assert client.get("/api/projects", headers=bob_headers).json() == []
    assert client.get("/api/affiliates", headers=bob_headers).json() == []
    assert client.get("/api/stats", headers=bob_headers).json() == {
        "total_receivables": 0,
        "total_payments": 0,
        "net_balance": 0,
    }
    assert client.get(f"/api/projects/{pid}", headers=bob_headers).status_code == 404
    assert client.get(f"/api/projects/{pid}/transactions", headers=bob_headers).status_code == 404
    assert client.get(f"/api/affiliates/{aid}/transactions", headers=bob_headers).status_code == 404
    assert client.get(f"/api/attachments/{att_id}/download?token={bob_token}").status_code == 404
    assert client.delete(f"/api/projects/{pid}", headers=bob_headers).status_code == 404

    del_att = client.delete(f"/api/attachments/{att_id}", headers=alice_headers)
    assert del_att.status_code == 204


def test_postgres_sql_adapter_conversion() -> None:
    assert _adapt_sql_for_postgres("SELECT * FROM users WHERE id = ?") == "SELECT * FROM users WHERE id = %s"
    assert (
        _adapt_sql_for_postgres("INSERT INTO projects (user_id, name) VALUES (?, ?)")
        == "INSERT INTO projects (user_id, name) VALUES (%s, %s) RETURNING id"
    )
