import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID

from argon2 import PasswordHasher
from fastapi import Depends, Header, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Device, Login, User

passwords = PasswordHasher()
bearer = HTTPBearer(auto_error=False)


def digest(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


def issue(db: Session, user: User):
    token = secrets.token_urlsafe(32)
    db.add(
        Login(
            digest=digest(token),
            user_id=user.id,
            expires_at=datetime.now(timezone.utc) + timedelta(hours=12),
        )
    )
    return {"token": token, "email": user.email, "user_id": user.id}


def owner(
    db: Session = Depends(get_db), auth: HTTPAuthorizationCredentials | None = Depends(bearer)
) -> UUID:
    if auth:
        db.info["login"] = digest(auth.credentials)
        uid = db.scalar(
            select(Login.user_id).where(
                Login.digest == db.info["login"], Login.expires_at > func.clock_timestamp()
            )
        )
        if uid:
            return uid
    raise HTTPException(401, "Sign in again.")


def available(db: Session, uid: UUID, *, final=False):
    query = select(User.erasing).where(User.id == uid)
    if final:
        query = query.with_for_update(read=True)
    if db.scalar(query) is not False:
        raise HTTPException(409, "Account erased or erasure in progress.")


def lock_owner(db: Session, uid: UUID):
    # Serialize this owner's work. Erase announces itself before joining this queue.
    db.execute(select(func.pg_advisory_xact_lock(uid.int & ((1 << 63) - 1))))


def guarded(uid: UUID = Depends(owner), db: Session = Depends(get_db)) -> UUID:
    lock_owner(db, uid)
    available(db, uid)
    return uid


def finish(db: Session, uid: UUID):
    db.flush()
    # The shared row lock orders this commit against a concurrent erase announcement.
    available(db, uid, final=True)
    db.commit()


def paired(
    device_id: UUID,
    secret: str = Header(alias="X-Device-Secret", default=""),
    uid: UUID = Depends(guarded),
    db: Session = Depends(get_db),
) -> Device:
    device = db.scalar(select(Device).where(Device.id == device_id, Device.user_id == uid))
    if not device or not secrets.compare_digest(device.secret_digest, digest(secret)):
        raise HTTPException(404, "Device unavailable.")
    return device
