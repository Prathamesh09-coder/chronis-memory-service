from datetime import datetime, timedelta, timezone
from uuid import UUID

import pytest
from sqlalchemy import delete, update

from app.database import SessionLocal
from app.models import Login, User
from app.services.access import passwords


@pytest.mark.review
def test_login_logout_and_hash(client, account):
    info, headers, uid = account()
    with SessionLocal() as db:
        stored = db.get(User, UUID(uid)).password_hash
        assert info["password"] not in stored
        assert passwords.verify(stored, info["password"])
    assert client.post("/api/signup", json=info).status_code == 409
    assert client.post("/api/login", json=info).status_code == 200
    assert client.post("/api/login", json=dict(info, password="wrong-password")).status_code == 401
    assert client.post("/api/logout", headers=headers).status_code == 204
    assert client.post("/api/logout", headers=headers).status_code == 401
    assert client.post("/api/logout").status_code == 401
    assert client.post("/api/logout", headers={"Authorization": "Bearer wrong"}).status_code == 401


@pytest.mark.review
def test_expired_token_and_cross_user_logout(client, account):
    _, alice, uid_a = account()
    _, bob, _ = account()
    assert client.post("/api/logout", headers=bob).status_code == 204
    assert client.get("/api/devices", headers=alice).status_code == 200
    with SessionLocal.begin() as db:
        db.execute(
            update(Login)
            .where(Login.user_id == UUID(uid_a))
            .values(expires_at=datetime.now(timezone.utc) - timedelta(seconds=1))
        )
    assert client.get("/api/devices", headers=alice).status_code == 401


@pytest.mark.review
def test_login_erasing_message_and_concurrent_delete(client, account, monkeypatch):
    from app.routers import accounts

    info, _, uid = account()
    unknown = client.post(
        "/api/login", json={"email": "nobody@example.test", "password": info["password"]}
    )
    with SessionLocal.begin() as db:
        db.execute(update(User).where(User.id == UUID(uid)).values(erasing=True))
    erasing_right = client.post("/api/login", json=info)
    erasing_wrong = client.post("/api/login", json=dict(info, password="wrong-password"))
    assert unknown.status_code == erasing_right.status_code == erasing_wrong.status_code == 401
    assert (
        unknown.json()["detail"]
        == erasing_right.json()["detail"]
        == erasing_wrong.json()["detail"]
    )

    # Simulate account deletion completing after Argon2 verify but before lock_owner returns.
    info2, _, uid2 = account()
    original_lock = accounts.lock_owner

    def delete_then_lock(db, target_uid):
        with SessionLocal.begin() as other:
            other.execute(delete(User).where(User.id == target_uid))
        original_lock(db, target_uid)

    monkeypatch.setattr(accounts, "lock_owner", delete_then_lock)
    raced = client.post("/api/login", json=info2)
    assert raced.status_code == 401
    assert raced.json()["detail"] == unknown.json()["detail"]
