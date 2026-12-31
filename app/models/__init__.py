from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    LargeBinary,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    type_annotation_map = {datetime: DateTime(timezone=True)}


class User(Base):
    __tablename__ = "users"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    password_hash: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=func.clock_timestamp())
    erasing: Mapped[bool] = mapped_column(default=False)


class Login(Base):
    __tablename__ = "logins"
    digest: Mapped[bytes] = mapped_column(primary_key=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime]


class Device(Base):
    __tablename__ = "devices"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    secret_digest: Mapped[bytes]
    registered_at: Mapped[datetime] = mapped_column(server_default=func.clock_timestamp())


class Report(Base):
    __tablename__ = "switch_reports"
    device_id: Mapped[UUID] = mapped_column(
        ForeignKey("devices.id", ondelete="CASCADE"), primary_key=True
    )
    report_id: Mapped[UUID] = mapped_column(primary_key=True)
    is_on: Mapped[bool]
    reported_at: Mapped[datetime] = mapped_column(server_default=func.clock_timestamp())
    __table_args__ = (UniqueConstraint("device_id", "reported_at"),)


class Event(Base):
    __tablename__ = "events"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    device_id: Mapped[UUID] = mapped_column(ForeignKey("devices.id", ondelete="CASCADE"))
    event_id: Mapped[str] = mapped_column(String(128))
    captured_at: Mapped[datetime]
    offset_minutes: Mapped[int]
    received_at: Mapped[datetime] = mapped_column(server_default=func.clock_timestamp())
    text: Mapped[str]
    sequence: Mapped[int] = mapped_column(BigInteger)
    __table_args__ = (
        UniqueConstraint("device_id", "event_id", name="uq_device_event"),
        CheckConstraint("octet_length(text) BETWEEN 1 AND 4096", name="payload_size"),
        Index("event_order", "device_id", "captured_at", "sequence"),
    )


class Evidence(Base):
    # A memory is a group of evidence rows. No separate, empty memory can exist.
    __tablename__ = "evidence"
    memory_id: Mapped[UUID] = mapped_column(primary_key=True)
    event_pk: Mapped[UUID] = mapped_column(
        ForeignKey("events.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    kind: Mapped[str] = mapped_column(String(12))
    sentence: Mapped[str]


class Export(Base):
    __tablename__ = "exports"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    started_at: Mapped[datetime]
    status: Mapped[str] = mapped_column(String(12), default="pending")
    snapshot: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    document: Mapped[bytes | None] = mapped_column(LargeBinary)


class Audit(Base):
    __tablename__ = "erase_audit"
    user_id: Mapped[UUID] = mapped_column(primary_key=True)
    erased_at: Mapped[datetime] = mapped_column(primary_key=True)
    counts: Mapped[dict] = mapped_column(JSONB)


class Removed(Base):
    __tablename__ = "removed_sources"
    device_id: Mapped[UUID] = mapped_column(
        ForeignKey("devices.id", ondelete="CASCADE"), primary_key=True
    )
    fingerprint: Mapped[bytes] = mapped_column(primary_key=True)
