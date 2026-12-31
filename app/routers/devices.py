import hmac
import secrets
from datetime import timedelta
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Device, Event, Removed, Report
from app.schemas import Batch, Question, Registration, Switch
from app.services import audit
from app.services.access import available, digest, finish, guarded, paired
from app.services.memories import events_for, local_time, memories, rebuild, recall

router = APIRouter()


def reports(db, device):
    return db.scalars(
        select(Report).where(Report.device_id == device.id).order_by(Report.reported_at.desc())
    ).all()


def device_data(db, device):
    history = reports(db, device)
    return {
        "id": device.id,
        "name": device.name,
        "registered_at": device.registered_at,
        "is_on": bool(history and history[0].is_on),
        "history": [
            {"is_on": r.is_on, "reported_at": r.reported_at, "report_id": r.report_id}
            for r in history
        ],
    }


def event_data(event):
    return {
        "id": event.id,
        "device_id": event.device_id,
        "event_id": event.event_id,
        "text": event.text,
        "captured_at": local_time(event),
        "received_at": event.received_at,
        "sequence": event.sequence,
    }


@router.get("/devices")
def list_devices(uid: UUID = Depends(guarded), db: Session = Depends(get_db)):
    return [
        device_data(db, d)
        for d in db.scalars(
            select(Device).where(Device.user_id == uid).order_by(Device.registered_at)
        )
    ]


@router.post("/devices", status_code=201)
def register(body: Registration, uid: UUID = Depends(guarded), db: Session = Depends(get_db)):
    secret = secrets.token_urlsafe(32)
    device = Device(user_id=uid, name=body.name.strip(), secret_digest=digest(secret))
    db.add(device)
    db.flush()
    db.add(
        Report(
            device_id=device.id, report_id=uuid4(), is_on=False, reported_at=device.registered_at
        )
    )
    db.flush()
    result = device_data(db, device) | {"secret": secret}
    finish(db, uid)
    return result


@router.post("/devices/{device_id}/switch")
def switch(body: Switch, device: Device = Depends(paired), db: Session = Depends(get_db)):
    previous = db.get(Report, (device.id, body.report_id))
    if previous and previous.is_on != body.is_on:
        raise HTTPException(409, "A report ID cannot change state.")
    if previous is None:
        db.add(Report(device_id=device.id, report_id=body.report_id, is_on=body.is_on))
    result = device_data(db, device)
    finish(db, device.user_id)
    return result


def fingerprint(device, event_id):
    return hmac.digest(device.secret_digest, event_id.encode(), "sha256")


def store_batch(db, device, batch):
    history = reports(db, device)
    if not history or not history[0].is_on:
        raise HTTPException(409, "Capture is off.")
    now = db.scalar(select(func.clock_timestamp()))
    inserted = 0
    for item in batch.events:
        if db.get(Removed, (device.id, fingerprint(device, item.event_id))):
            raise HTTPException(409, "This event ID was removed. Batch cancelled.")
        if len(item.text.encode("utf-8")) > 4096:
            raise HTTPException(413, "Transcript exceeds the 4096 UTF-8 byte limit.")
        state = next((r for r in history if r.reported_at <= item.captured_at), None)
        if not state or not state.is_on or item.captured_at > now:
            raise HTTPException(
                409, "Capture must fall within an enabled interval and cannot be in the future."
            )
        offset = int(item.captured_at.utcoffset() / timedelta(minutes=1))
        stmt = insert(Event).values(device_id=device.id, **item.model_dump(), offset_minutes=offset)
        stmt = stmt.on_conflict_do_nothing(constraint="uq_device_event").returning(Event.id)
        if db.scalar(stmt):
            inserted += 1
        else:
            old = db.scalar(
                select(Event).where(Event.device_id == device.id, Event.event_id == item.event_id)
            )
            if (old.text, old.captured_at, old.offset_minutes, old.sequence) != (
                item.text,
                item.captured_at,
                offset,
                item.sequence,
            ):
                raise HTTPException(
                    409, "Event ID already exists with different data. Batch cancelled."
                )
    if inserted:
        rebuild(db, device.user_id)
    return {"inserted": inserted, "duplicates": len(batch.events) - inserted}


@router.post("/devices/{device_id}/events")
def ingest(body: Batch, device: Device = Depends(paired), db: Session = Depends(get_db)):
    result = store_batch(db, device, body)
    finish(db, device.user_id)
    return result


@router.get("/events")
def events(uid: UUID = Depends(guarded), db: Session = Depends(get_db)):
    return [event_data(e) for e in db.scalars(events_for(uid))]


@router.post("/recall")
def ask(body: Question, uid: UUID = Depends(guarded), db: Session = Depends(get_db)):
    return recall(db, uid, body.question)


@router.delete("/events/{event_pk}", status_code=204)
def remove_event(event_pk: UUID, uid: UUID = Depends(guarded), db: Session = Depends(get_db)):
    event = db.scalar(events_for(uid).where(Event.id == event_pk))
    if not event:
        raise HTTPException(404, "Event unavailable.")
    device = db.get(Device, event.device_id)
    db.add(Removed(device_id=device.id, fingerprint=fingerprint(device, event.event_id)))
    old_memories = {m["memory_id"] for m in memories(db, uid)}
    db.delete(event)
    rebuild(db, uid)
    remaining = {m["memory_id"] for m in memories(db, uid)}
    available(db, uid, final=True)
    audit.record(db, uid, {"events": 1, "memories": len(old_memories - remaining)})
    db.commit()
