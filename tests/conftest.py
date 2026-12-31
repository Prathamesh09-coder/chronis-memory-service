import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, update
from sqlalchemy.engine import make_url

# Isolate every run using a fresh schema. No drop or truncate on application tables.
from app import database
from app.main import app
from app.models import Device, Report

url = make_url(database.connection_url())
schema = "test_" + uuid4().hex
isolated = url.update_query_dict({"options": "-csearch_path=" + schema})
os.environ["DATABASE_URL"] = isolated.render_as_string(hide_password=False)

database.engine.dispose()
database.engine = create_engine(isolated, hide_parameters=True)
database.SessionLocal.configure(bind=database.engine)


@pytest.fixture(scope="session", autouse=True)
def test_schema():
    admin = create_engine(url)
    with admin.begin() as con:
        con.exec_driver_sql(f"CREATE SCHEMA {schema}")
    try:
        with TemporaryDirectory() as temp:
            os.environ["AUDIT_FILE"] = str(Path(temp) / "receipts")
            command.upgrade(Config("alembic.ini"), "head")
            yield
    finally:
        database.engine.dispose()
        with admin.begin() as con:
            con.exec_driver_sql(f"DROP SCHEMA {schema} CASCADE")
        admin.dispose()


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def account(client):
    def register():
        info = {"email": f"{uuid4()}@example.test", "password": "Demo-pass-382!"}
        response = client.post("/api/signup", json=info)
        assert response.status_code == 201, response.text
        data = response.json()
        return info, {"Authorization": "Bearer " + data["token"]}, data["user_id"]

    return register


@pytest.fixture
def paired(client, account):
    def make(headers=None, *, days=90):
        if headers is None:
            _, headers, _ = account()
        device = client.post("/api/devices", headers=headers, json={"name": "Locket"}).json()
        path = "/api/devices/" + device["id"]
        headers = headers | {"X-Device-Secret": device["secret"]}
        # Backdate registration and the initial off report only in this isolated fixture.
        start = datetime.now(timezone.utc) - timedelta(days=days)
        ident = UUID(device["id"])
        with database.SessionLocal.begin() as db:
            db.execute(update(Device).where(Device.id == ident).values(registered_at=start))
            db.execute(update(Report).where(Report.device_id == ident).values(reported_at=start))
            db.add(
                Report(
                    device_id=ident,
                    report_id=uuid4(),
                    reported_at=start + timedelta(seconds=1),
                    is_on=True,
                )
            )
        return path, headers

    return make


@pytest.fixture
def capture():
    def make(event_id="sample", text="I will visit Pune.", days=1, seq=1):
        when = datetime.now(timezone.utc) - timedelta(days=days)
        return dict(event_id=event_id, text=text, captured_at=when.isoformat(), sequence=seq)

    return make
