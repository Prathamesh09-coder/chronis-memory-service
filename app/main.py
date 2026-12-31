from fastapi import FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.database import SessionLocal
from app.models import User
from app.routers import accounts

app = FastAPI(title="Chronis", version="1.0")
app.include_router(accounts.router, prefix="/api")


@app.middleware("http")
async def privacy_headers(request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@app.exception_handler(SQLAlchemyError)
async def database_error(request, exc):
    return JSONResponse({"detail": "Storage temporarily unavailable."}, status_code=503)


@app.get("/health")
def health():
    with SessionLocal() as db:
        db.execute(select(User.id).limit(1))
    return {"status": "ok"}
