import json
import os
from collections import Counter
from datetime import timezone
from hashlib import sha256
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import func, select

from app.models import Audit


def receipt_path():
    return Path(os.getenv("AUDIT_FILE", ".state/receipts"))


def fingerprint(entry):
    value = [str(entry.user_id), entry.erased_at.astimezone(timezone.utc).isoformat(), entry.counts]
    return sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def witness(entry):
    # One digest per erase in a separate filesystem, outside the database.
    path = receipt_path()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(path, os.O_APPEND | os.O_CREAT | os.O_WRONLY, 0o600)
    try:
        if os.write(fd, (fingerprint(entry) + "\n").encode("ascii")) != 65:
            raise OSError("Incomplete audit receipt")
        os.fsync(fd)
    finally:
        os.close(fd)


def verify(db):
    path = receipt_path()
    expected = Counter(path.read_bytes().splitlines()) if path.exists() else Counter()
    actual = Counter(fingerprint(row).encode("ascii") for row in db.scalars(select(Audit)))
    return actual == expected


def record(db, uid, counts):
    entry = Audit(user_id=uid, erased_at=db.scalar(select(func.clock_timestamp())), counts=counts)
    db.add(entry)
    db.flush()
    try:
        witness(entry)
    except OSError:
        raise HTTPException(503, "Audit storage unavailable. Retry erasure.") from None
    return entry
