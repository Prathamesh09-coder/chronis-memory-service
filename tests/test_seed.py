from sqlalchemy import func, select

from app.database import SessionLocal
from app.models import Device, Event, User
from scripts.seed import seed


def test_seed_is_repeatable(client):
    password = "sample-login-804"
    with SessionLocal.begin() as db:
        assert seed(db, password) == 2
        assert seed(db, password) == 0
        assert (
            db.scalar(
                select(func.count())
                .select_from(Event)
                .join(Device)
                .join(User)
                .where(User.email == "alice@example.test")
            )
            == 6
        )
    info = client.post(
        "/api/login", json={"email": "alice@example.test", "password": password}
    ).json()
    response = client.post(
        "/api/recall",
        headers={"Authorization": "Bearer " + info["token"]},
        json={"question": "What did I repeat?"},
    )
    assert len(response.json()["citations"][0]["sources"]) == 3
