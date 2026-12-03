from contextlib import asynccontextmanager
from http.cookies import CookieError, SimpleCookie
from pathlib import Path

import jwt
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api import auth, chat, documents
from app.auth import COOKIE_NAME
from app.config import settings
from app.db import engine, init_db

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
UPLOAD_PATH = "/api/ingest/upload"
UPLOAD_SLACK = 1024 * 1024  # multipart headers and boundaries
JSON_LIMIT = 1024 * 1024


def _has_session(scope: Scope) -> bool:
    header = dict(scope["headers"]).get(b"cookie", b"").decode("latin-1")
    try:
        morsel = SimpleCookie(header).get(COOKIE_NAME)
    except CookieError:
        return False
    if morsel is None:
        return False
    try:
        jwt.decode(morsel.value, settings.jwt_secret, algorithms=["HS256"])
    except jwt.InvalidTokenError:
        return False
    return True


class BodyLimit:
    """Cut the stream at the limit so an oversized body never spools to disk.

    A FastAPI dependency runs after the body is parsed, and the parser writes
    the whole body to a temp file first, so the check lives on receive().
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        is_upload = scope["path"] == UPLOAD_PATH
        if is_upload and not _has_session(scope):
            # Reject before FastAPI parses (and spools) an anonymous upload.
            response = JSONResponse({"detail": "Not authenticated"}, status_code=401)
            await response(scope, receive, send)
            return

        limit = settings.upload_max_bytes + UPLOAD_SLACK if is_upload else JSON_LIMIT
        detail = "File is too large" if is_upload else "Request body is too large"

        length = dict(scope["headers"]).get(b"content-length", b"").decode()
        if length.isdigit() and int(length) > limit:
            response = JSONResponse({"detail": detail}, status_code=413)
            await response(scope, receive, send)
            return

        received = 0

        async def counted() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    # Raised inside the app, so FastAPI turns it into a 413.
                    raise HTTPException(status_code=413, detail=detail)
            return message

        await self.app(scope, counted, send)


class SecurityHeaders:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope["path"]

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["X-Content-Type-Options"] = "nosniff"
                headers["X-Frame-Options"] = "DENY"
                headers["Referrer-Policy"] = "no-referrer"
                headers["Content-Security-Policy"] = (
                    "default-src 'self'; img-src 'self' data:; "
                    "style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; "
                    "base-uri 'self'; form-action 'self'"
                )
                if settings.cookie_secure:
                    headers["Strict-Transport-Security"] = (
                        "max-age=31536000; includeSubDomains"
                    )
                content_type = headers.get("content-type", "")
                if path.startswith("/api/") or content_type.startswith("text/html"):
                    headers["Cache-Control"] = "no-store"
            await send(message)

        await self.app(scope, receive, send_with_headers)


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="Private RAG",
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)
app.add_middleware(BodyLimit)
app.add_middleware(SecurityHeaders)
app.include_router(auth.router)
app.include_router(documents.router)
app.include_router(chat.router)


@app.get("/api/health")
def health() -> dict[str, str]:
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    return {"db": "ok"}


if (STATIC_DIR / "index.html").is_file():
    app.mount("/assets", StaticFiles(directory=STATIC_DIR / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not found")
        return FileResponse(STATIC_DIR / "index.html")
