import json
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


MAX_REQUEST_BODY_BYTES = 1_048_576  # 1 MiB limit before JSON parsing
PRIVACY_HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}


class MaxBodySizeMiddleware:
    """Enforce a hard byte limit on HTTP request bodies before JSON parsing."""

    def __init__(self, asgi_app, max_bytes: int = MAX_REQUEST_BODY_BYTES):
        self.app = asgi_app
        self.max_bytes = max_bytes

    async def _send_error(self, send, status: int, detail: str):
        payload = json.dumps({"detail": detail}).encode("utf-8")
        headers = [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(payload)).encode("ascii")),
            *((k.lower().encode("ascii"), v.encode("ascii")) for k, v in PRIVACY_HEADERS.items()),
        ]
        await send({"type": "http.response.start", "status": status, "headers": headers})
        await send({"type": "http.response.body", "body": payload})

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        content_length = None
        for key, value in scope.get("headers", ()):
            if key.lower() == b"content-length":
                if content_length is not None:
                    await self._send_error(send, 400, "Invalid Content-Length header.")
                    return
                content_length = value

        if content_length is not None:
            try:
                declared = int(content_length)
            except ValueError:
                await self._send_error(send, 400, "Invalid Content-Length header.")
                return
            if declared < 0:
                await self._send_error(send, 400, "Invalid Content-Length header.")
                return
            if declared > self.max_bytes:
                await self._send_error(send, 413, "Request body exceeds the 1 MiB limit.")
                return

        chunks = []
        total = 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            total += len(chunk)
            if total > self.max_bytes:
                await self._send_error(send, 413, "Request body exceeds the 1 MiB limit.")
                return
            chunks.append(chunk)
            if not message.get("more_body", False):
                break

        full_body = b"".join(chunks)
        delivered = False

        async def replay_receive():
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": full_body, "more_body": False}
            return await receive()

        await self.app(scope, replay_receive, send)


app = FastAPI(title="Chronis", version="1.0", lifespan=lifespan)
app.add_middleware(MaxBodySizeMiddleware)
app.include_router(controls.router, prefix="/api")
app.include_router(accounts.router, prefix="/api")
app.include_router(devices.router, prefix="/api")


@app.middleware("http")
async def privacy_headers(request, call_next):
    response = await call_next(request)
    for header, value in PRIVACY_HEADERS.items():
        response.headers[header] = value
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
