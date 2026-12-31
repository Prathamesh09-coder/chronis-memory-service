import json
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Response
from fastapi.encoders import jsonable_encoder
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.database import SessionLocal, get_db
from app.models import (
    Device,
    Event,
    Evidence,
    Export,
    Login,
    Removed,
    Report,
    User,
)
from app.routers.devices import device_data, event_data
from app.services import audit
from app.services.access import finish, guarded, lock_owner, owner
from app.services.memories import events_for, memories

router = APIRouter()


def describe(job):
    return {"id": job.id, "status": job.status, "started_at": job.started_at}


def materialize(job_id: UUID):
    # Transact on one job. Erase either removes it first or waits for this row.
    with SessionLocal.begin() as db:
        job = db.scalar(
            select(Export).where(Export.id == job_id, Export.status == "pending").with_for_update()
        )
        if job is None:
            return
        try:
            job.document = json.dumps(job.snapshot, ensure_ascii=False, indent=2).encode()
            job.status = "ready"
        except (ValueError, TypeError):
            job.status = "failed"
        job.snapshot = None


def resume_pending():
    with SessionLocal() as db:
        pending = db.scalars(select(Export.id).where(Export.status == "pending")).all()
    for job_id in pending:
        materialize(job_id)


@router.post("/exports", status_code=202)
def start_export(
    tasks: BackgroundTasks, uid: UUID = Depends(guarded), db: Session = Depends(get_db)
):
    # The same owner lock guards mutations. Freeze membership now, before rendering.
    start = db.scalar(select(func.clock_timestamp()))
    user = db.get(User, uid)
    devices = db.scalars(select(Device).where(Device.user_id == uid).order_by(Device.registered_at))
    events = db.scalars(events_for(uid).where(Event.captured_at <= start))
    snapshot = {
        "started_at": start,
        "owner": {"id": user.id, "email": user.email, "created_at": user.created_at},
        "devices": [device_data(db, d) for d in devices],
        "events": [event_data(e) for e in events],
        "memories": [
            m for m in memories(db, uid) if all(s["captured_at"] <= start for s in m["sources"])
        ],
    }
    job = Export(user_id=uid, started_at=start, snapshot=jsonable_encoder(snapshot))
    db.add(job)
    finish(db, uid)
    tasks.add_task(materialize, job.id)
    return describe(job)


def owned_job(job_id: UUID, uid: UUID = Depends(guarded), db: Session = Depends(get_db)):
    job = db.scalar(select(Export).where(Export.id == job_id, Export.user_id == uid))
    if not job:
        raise HTTPException(404, "Export unavailable.")
    return job


@router.get("/exports/{job_id}")
def status(job: Export = Depends(owned_job)):
    return describe(job)


@router.get("/exports/{job_id}/download")
def download(job: Export = Depends(owned_job)):
    if job.status != "ready":
        raise HTTPException(409, "Export is not ready.")
    return Response(
        job.document,
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="chronis.json"'},
    )


def counts_for(db, uid):
    owned = select(Device.id).where(Device.user_id == uid)
    sources = select(Event.id).where(Event.device_id.in_(owned))

    def count(model, predicate):
        return db.scalar(select(func.count()).select_from(model).where(predicate))

    return {
        "devices": count(Device, Device.user_id == uid),
        "switch_reports": count(Report, Report.device_id.in_(owned)),
        "events": count(Event, Event.device_id.in_(owned)),
        "memories": db.scalar(
            select(func.count(func.distinct(Evidence.memory_id))).where(
                Evidence.event_pk.in_(sources)
            )
        ),
        "removed_sources": count(Removed, Removed.device_id.in_(owned)),
        "exports": count(Export, Export.user_id == uid),
        "sessions": count(Login, Login.user_id == uid),
    }


def announce(db, uid):
    # Publish intent independently so an already running ingest can roll back.
    db.execute(update(User).where(User.id == uid).values(erasing=True))
    db.commit()


@router.delete("/account")
def erase(uid: UUID = Depends(owner), db: Session = Depends(get_db)):
    announce(db, uid)
    lock_owner(db, uid)
    if not db.get(User, uid):
        raise HTTPException(409, "Already erased.")
    counts = counts_for(db, uid)
    db.execute(delete(User).where(User.id == uid))
    entry = audit.record(db, uid, counts)
    db.commit()
    return {"user_id": entry.user_id, "erased_at": entry.erased_at, "counts": entry.counts}
