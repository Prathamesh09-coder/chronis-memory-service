import os
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from alembic import command
from alembic.config import Config

# Isolate every run using a fresh schema. No drop or truncate on application tables.
from app.database import connection_url
url = make_url(connection_url())
schema = "test_" + uuid4().hex
isolated = url.update_query_dict({"options": "-csearch_path=" + schema})
os.environ["DATABASE_URL"] = isolated.render_as_string(hide_password=False)

from app import database
database.engine.dispose()
database.engine = create_engine(isolated, hide_parameters=True)
database.SessionLocal.configure(bind=database.engine)

from app.main import app
from fastapi.testclient import TestClient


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
