from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.database import SessionLocal
from app.models import User
from app.routers import accounts, controls, devices


@asynccontextmanager
async def lifespan(app):
    controls.resume_pending()
    yield


app = FastAPI(title="Chronis", version="1.0", lifespan=lifespan)
app.include_router(controls.router, prefix="/api")
app.include_router(accounts.router, prefix="/api")
app.include_router(devices.router, prefix="/api")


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


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    # Even an unknown field name can be private. Never return the input or location.
    return JSONResponse(
        {"detail": "Invalid request. Check fields, lengths and timestamps with offsets."},
        status_code=422,
    )


static = Path(__file__).parent / "static"
app.mount("/assets", StaticFiles(directory=static), name="assets")


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(
        static / "index.html",
        headers={
            "Content-Security-Policy": "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        },
    )
