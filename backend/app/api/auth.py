import ipaddress
from time import monotonic

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import (
    DUMMY_HASH,
    create_token,
    current_user,
    hash_password,
    set_session_cookie,
    verify_password,
)
from app.config import settings
from app.db import get_db
from app.models import User
from app.schemas import LoginIn, SignupIn, UserOut

router = APIRouter(prefix="/api/auth", tags=["auth"])

# shortcut: per-process counters; move to Redis if the API runs more than one process.
MAX_FAILURES = 5
MAX_IP_FAILURES = 50
FAILURE_WINDOW_SECONDS = 15 * 60
PRUNE_AT = 10_000
FAILURES: dict[str, tuple[int, float]] = {}


def _is_trusted_proxy(host: str) -> bool:
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    for entry in settings.trusted_proxies.split(","):
        entry = entry.strip()
        if not entry:
            continue
        try:
            if address in ipaddress.ip_network(entry, strict=False):
                return True
        except ValueError:
            continue
    return False


def _client_host(request: Request) -> str:
    peer = request.client.host if request.client else "unknown"
    # Only believe X-Forwarded-For when the socket peer is a proxy we named.
    if _is_trusted_proxy(peer):
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return peer


def _failure_key(request: Request, email: str) -> str:
    return f"{email}|{_client_host(request)}"


def _prune() -> None:
    if len(FAILURES) < PRUNE_AT:
        return
    now = monotonic()
    for key, (_, first) in list(FAILURES.items()):
        if now - first > FAILURE_WINDOW_SECONDS:
            del FAILURES[key]


def _record_failure(key: str) -> None:
    _prune()
    count, first = FAILURES.get(key, (0, monotonic()))
    if monotonic() - first > FAILURE_WINDOW_SECONDS:
        count, first = 0, monotonic()
    FAILURES[key] = (count + 1, first)


def _is_locked(key: str, limit: int = MAX_FAILURES) -> bool:
    count, first = FAILURES.get(key, (0, 0.0))
    if count < limit:
        return False
    if monotonic() - first > FAILURE_WINDOW_SECONDS:
        del FAILURES[key]
        return False
    return True


@router.post("/signup", response_model=UserOut, status_code=201)
def signup(body: SignupIn, response: Response, db: Session = Depends(get_db)):
    if not settings.allow_signup and db.scalar(select(User.id).limit(1)) is not None:
        raise HTTPException(status_code=403, detail="Signup is closed")

    email = body.email.strip().lower()
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(status_code=409, detail="Email already registered")

    user = User(email=email, password_hash=hash_password(body.password))
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409, detail="Email already registered"
        ) from None
    db.refresh(user)
    set_session_cookie(response, create_token(user.id))
    return user


@router.post("/login", response_model=UserOut)
def login(
    body: LoginIn,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    email = body.email.strip().lower()
    key = _failure_key(request, email)
    ip_key = f"*|{_client_host(request)}"
    if _is_locked(key) or _is_locked(ip_key, MAX_IP_FAILURES):
        raise HTTPException(
            status_code=429, detail="Too many failed attempts. Try again later."
        )

    user = db.scalar(select(User).where(User.email == email))
    if user is None:
        verify_password(DUMMY_HASH, body.password)
        _record_failure(key)
        _record_failure(ip_key)
        raise HTTPException(status_code=401, detail="Invalid email or password")
    if not verify_password(user.password_hash, body.password):
        _record_failure(key)
        _record_failure(ip_key)
        raise HTTPException(status_code=401, detail="Invalid email or password")

    FAILURES.pop(key, None)
    set_session_cookie(response, create_token(user.id))
    return user


@router.post("/logout")
def logout(response: Response):
    response.delete_cookie("session", path="/")
    return {"ok": True}


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(current_user)):
    return user
