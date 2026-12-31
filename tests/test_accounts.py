from uuid import UUID

import pytest

from app.database import SessionLocal
from app.models import User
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
