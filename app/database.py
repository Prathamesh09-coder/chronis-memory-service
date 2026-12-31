import os

from sqlalchemy import URL, create_engine
from sqlalchemy.orm import sessionmaker


def connection_url():
    if "DATABASE_URL" in os.environ:
        return os.environ["DATABASE_URL"]
    return URL.create(
        "postgresql+psycopg",
        username="chronis",
        password=os.environ["POSTGRES_PASSWORD"],
        host="db",
        database="chronis",
    )


engine = create_engine(
    connection_url(), hide_parameters=True, pool_pre_ping=True, connect_args={"connect_timeout": 5}
)
SessionLocal = sessionmaker(engine, expire_on_commit=False)


def get_db():
    with SessionLocal() as db:
        yield db
