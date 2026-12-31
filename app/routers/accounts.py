import secrets
from uuid import UUID

from argon2.exceptions import VerifyMismatchError
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Login, User
from app.schemas import Account
from app.services.access import finish, issue, lock_owner, owner, passwords

router = APIRouter()
_dummy = passwords.hash(secrets.token_urlsafe(32))


@router.post("/signup", status_code=201)
def signup(body: Account, db: Session = Depends(get_db)):
    stmt = insert(User).values(
        email=body.email, password_hash=passwords.hash(body.password.get_secret_value())
    )
    user = db.scalar(stmt.on_conflict_do_nothing(index_elements=["email"]).returning(User))
    if not user:
        raise HTTPException(409, "Could not create this account.")
    result = issue(db, user)
    db.commit()
    return result


@router.post("/login")
def login(body: Account, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == body.email))
    try:
        passwords.verify(user.password_hash if user else _dummy, body.password.get_secret_value())
    except VerifyMismatchError:
        raise HTTPException(401, "Incorrect email or password.") from None
    if not user:
        raise HTTPException(401, "Incorrect email or password.")
    # Acquire the owner lock only after slow Argon2 verification finishes.
    lock_owner(db, user.id)
    if db.scalar(select(User.erasing).where(User.id == user.id)) is not False:
        raise HTTPException(401, "Incorrect email or password.")
    result = issue(db, user)
    finish(db, user.id)
    return result


@router.post("/logout", status_code=204)
def logout(uid: UUID = Depends(owner), db: Session = Depends(get_db)):
    db.execute(delete(Login).where(Login.user_id == uid, Login.digest == db.info["login"]))
    db.commit()
