from concurrent.futures import ThreadPoolExecutor
from threading import Event as Signal
from uuid import UUID

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app.database import SessionLocal
from app.models import Audit, Device, Event, Export, User
from app.routers import controls, devices
from app.services import audit

pytestmark = pytest.mark.review


def test_snapshot_ignores_late_arrival_and_foreign_data(client, paired, capture, monkeypatch):
    path, h = paired()
    other, b = paired()

    def post(p, auth, item):
        client.post(p + "/events", headers=auth, json={"events": [item]}).raise_for_status()

    post(path, h, capture("early", "I decided to meet Ravi."))
    post(other, b, capture("private", "I decided to visit Ravi in Mumbai."))
    with monkeypatch.context() as m:
        m.setattr(controls, "materialize", lambda job_id: None)
        job = client.post("/api/exports", headers=h)
        assert job.status_code == 202
        link = "/api/exports/" + job.json()["id"]
        assert client.get(link, headers=h).json()["status"] == "pending"
        assert client.get(link + "/download", headers=h).status_code == 409
        post(path, h, capture("late", "I will go later.", days=10))
        post(path, h, capture("new", "I will go now.", days=0))
    controls.resume_pending()
    assert client.get(link, headers=b).status_code == 404
    assert client.get(link + "/download", headers=b).status_code == 404
    assert client.get(link, headers=h).json()["status"] == "ready"
    doc = client.get(link + "/download", headers=h)
    assert [e["event_id"] for e in doc.json()["events"]] == ["early"]
    assert len(doc.json()["memories"]) == 1
    for marker in ["Mumbai", "password", "digest", h["X-Device-Secret"], "I will go"]:
        assert marker not in doc.text
    assert client.delete("/api/account", headers=h).status_code == 200
    with SessionLocal() as db:
        assert db.get(Export, UUID(job.json()["id"])) is None
    assert client.get("/api/events", headers=b).json()[0]["event_id"] == "private"


def test_erase_and_integrity(client, paired, capture, account):
    _, headers, uid = account()
    path, h = paired(headers)
    batch = {"events": [capture(text="I will visit Pune.")]}
    client.post(path + "/events", headers=h, json=batch).raise_for_status()
    res = client.delete("/api/account", headers=h)
    assert res.status_code == 200
    assert client.post(path + "/events", headers=h, json=batch).status_code == 401
    assert (
        client.post(path + "/switch", headers=h, json={"is_on": True, "report_id": uid}).status_code
        == 401
    )
    with SessionLocal() as db:
        entry = db.scalar(select(Audit).where(Audit.user_id == UUID(uid)))
        assert set(Audit.__table__.columns.keys()) == {"user_id", "erased_at", "counts"}
        assert entry.counts["events"] == entry.counts["devices"] == entry.counts["memories"] == 1
        assert all(type(n) is int for n in entry.counts.values())
        assert db.get(User, UUID(uid)) is None
        assert db.get(Device, UUID(path.rsplit("/", 1)[1])) is None
        assert audit.verify(db)
        for op in [
            "UPDATE erase_audit SET counts='{}'",
            "DELETE FROM erase_audit",
            "TRUNCATE erase_audit",
        ]:
            with pytest.raises(DBAPIError, match="append only"):
                with db.begin_nested():
                    db.execute(text(op))
        # Model corruption in a disposable transaction. No application schema is modified.
        for op in [
            "UPDATE erase_audit SET counts='{}'",
            "DELETE FROM erase_audit WHERE user_id=:id",
            "TRUNCATE erase_audit",
        ]:
            savepoint = db.begin_nested()
            db.execute(text("ALTER TABLE erase_audit DISABLE TRIGGER immutable_audit"))
            db.execute(text(op), {"id": uid})
            db.expire_all()
            assert not audit.verify(db)
            savepoint.rollback()
            db.expire_all()
            assert audit.verify(db)


@pytest.mark.parametrize("pause_before_insert", [True, False])
def test_erase_refuses_overlapping_ingest(
    client, paired, capture, monkeypatch, pause_before_insert
):
    path, h = paired()
    waiting, announced = Signal(), Signal()
    original_store, original_announce = devices.store_batch, controls.announce

    def pause():
        waiting.set()
        assert announced.wait(8)

    def store(*args):
        if pause_before_insert:
            pause()
        result = original_store(*args)
        if not pause_before_insert:
            pause()
        return result

    def announce(*args):
        original_announce(*args)
        announced.set()

    monkeypatch.setattr(devices, "store_batch", store)
    monkeypatch.setattr(controls, "announce", announce)
    with ThreadPoolExecutor(max_workers=2) as pool:
        send = pool.submit(client.post, path + "/events", headers=h, json={"events": [capture()]})
        assert waiting.wait(8)
        erase = pool.submit(client.delete, "/api/account", headers=h)
        assert send.result(timeout=12).status_code == 409
        result = erase.result(timeout=12)
        assert result.status_code == 200
        assert result.json()["counts"]["events"] == 0
    with SessionLocal() as db:
        assert (
            db.scalar(select(Event).where(Event.device_id == UUID(path.rsplit("/", 1)[1]))) is None
        )


def test_one_receipt_per_erasure(client, paired, account, capture):
    _, auth, uid = account()
    path, h = paired(auth)
    client.post(
        path + "/events", headers=h, json={"events": [capture(), capture("next", seq=2)]}
    ).raise_for_status()
    for event in client.get("/api/events", headers=h).json():
        client.delete("/api/events/" + event["id"], headers=h).raise_for_status()
    client.delete("/api/account", headers=h).raise_for_status()
    with SessionLocal() as db:
        rows = db.scalars(
            select(Audit).where(Audit.user_id == UUID(uid)).order_by(Audit.erased_at)
        ).all()
        assert [e.counts["events"] for e in rows] == [1, 1, 0]
        assert rows[-1].counts["removed_sources"] == 2
        assert audit.verify(db)


def test_erase_retries_after_audit_io_failure(client, account, monkeypatch, tmp_path):
    _, h, _ = account()
    real_path = tmp_path / "receipts"
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("file")
    monkeypatch.setenv("AUDIT_FILE", str(blocker / "receipts"))
    assert client.delete("/api/account", headers=h).status_code == 503
    # While fenced, guarded routes stay refused, but erasure itself remains retryable.
    assert client.get("/api/devices", headers=h).status_code == 409
    monkeypatch.setenv("AUDIT_FILE", str(real_path))
    assert client.delete("/api/account", headers=h).status_code == 200
    assert real_path.exists()


def test_export_empty_account_clean(client, account):
    _, h, _ = account()
    job = client.post("/api/exports", headers=h)
    assert job.status_code == 202
    doc = client.get("/api/exports/" + job.json()["id"] + "/download", headers=h)
    assert doc.status_code == 200
    body = doc.json()
    assert body["devices"] == [] and body["events"] == [] and body["memories"] == []
    assert "password" not in doc.text and "digest" not in doc.text
