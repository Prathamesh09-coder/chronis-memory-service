"""Insert synthetic owner histories explicitly, never on application startup."""

import os
from datetime import datetime, timedelta, timezone
from getpass import getpass
from uuid import uuid4

from sqlalchemy import select

from app.database import SessionLocal
from app.models import Device, Event, Report, User
from app.services.access import digest, passwords
from app.services.memories import rebuild


def seed(db, password):
    if not 8 <= len(password) <= 256:
        raise ValueError("Use 8 to 256 characters for the demo password.")
    now = datetime.now(timezone.utc)
    created = 0
    for handle, title in (("alice", "Studio locket"), ("bob", "Commute locket")):
        email = f"{handle}@example.test"
        if db.scalar(select(User.id).where(User.email == email)):
            continue
        user = User(
            email=email, password_hash=passwords.hash(password), created_at=now - timedelta(days=35)
        )
        db.add(user)
        db.flush()
        for name in [title, "Weekend clip"] if handle == "alice" else [title]:
            device = Device(
                user_id=user.id,
                name=name,
                secret_digest=digest(str(uuid4())),
                registered_at=now - timedelta(days=32),
            )
            db.add(device)
            db.flush()
            db.add(
                Report(
                    device_id=device.id,
                    report_id=uuid4(),
                    is_on=True,
                    reported_at=device.registered_at,
                )
            )
            notes = [
                (8, "Walk by the river."),
                (5, "Walk by the river."),
                (2, "Walk by the river."),
                (1, "I decided to visit Pune last Tuesday."),
                (0, "I will meet Sam tomorrow."),
            ]
            if name == "Weekend clip":
                notes = [(4, "I will buy a sketchbook.")]
            if handle == "bob":
                notes = [(3, "I decided to take the train to Pune."), (2, "I will call Sam.")]
            for seq, (days, phrase) in enumerate(notes, 1):
                captured = now - timedelta(days=days, minutes=seq)
                db.add(
                    Event(
                        device_id=device.id,
                        event_id=f"event-{seq}",
                        sequence=seq,
                        text=phrase,
                        captured_at=captured,
                        offset_minutes=330,
                    )
                )
            db.add(Report(device_id=device.id, report_id=uuid4(), is_on=False, reported_at=now))
        rebuild(db, user.id)
        created += 1
    return created


if __name__ == "__main__":
    password = os.getenv("SEED_PASSWORD") or getpass("Choose a demo password (8–256 characters): ")
    with SessionLocal.begin() as db:
        created = seed(db, password)
    print(f"Created {created} accounts. Demo logins are alice@example.test and bob@example.test.")
    print("Register your own device to send new captures. Seeded devices are historical examples.")
