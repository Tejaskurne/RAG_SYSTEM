import ipaddress
import shutil
from pathlib import Path
from time import monotonic

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import func, select, text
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
from app.schemas import DeleteAccountIn, LoginIn, SignupIn, UserOut

router = APIRouter(prefix="/api/auth", tags=["auth"])

# shortcut: per-process counters; move to Redis if the API runs more than one process.
MAX_FAILURES = 5
MAX_IP_FAILURES = 50
FAILURE_WINDOW_SECONDS = 15 * 60
PRUNE_AT = 10_000
FAILURES: dict[str, tuple[int, float]] = {}
SIGNUPS: dict[str, list[float]] = {}
SIGNUP_WINDOW_SECONDS = 3600

# Temporary: signup is open, but capped at 20 accounts. Raise MAX_USERS (or
# remove the check) when the server can handle more users.
MAX_USERS = 20
SIGNUP_LOCK = 0x5347  # arbitrary; serializes the cap check across requests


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


def _signup_allowed(host: str) -> bool:
    now = monotonic()
    recent = [
        stamp
        for stamp in SIGNUPS.get(host, [])
        if now - stamp < SIGNUP_WINDOW_SECONDS
    ]
    SIGNUPS[host] = recent
    return len(recent) < settings.signup_ip_limit


@router.post("/signup", response_model=UserOut, status_code=201)
def signup(
    body: SignupIn,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    host = _client_host(request)
    if not _signup_allowed(host):
        raise HTTPException(
            status_code=429,
            detail="Too many signups from this address. Try again later.",
        )

    if not settings.allow_signup and db.scalar(select(User.id).limit(1)) is not None:
        raise HTTPException(status_code=403, detail="Signup is closed")

    # Serialize the count and insert so two simultaneous signups cannot both
    # take the last slot.
    db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": SIGNUP_LOCK})
    if db.scalar(select(func.count(User.id))) >= MAX_USERS:
        raise HTTPException(status_code=403, detail="Signup limit reached")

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
    SIGNUPS.setdefault(host, []).append(monotonic())
    set_session_cookie(response, create_token(user.id, user.token_version))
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
    set_session_cookie(response, create_token(user.id, user.token_version))
    return user


@router.post("/logout")
def logout(
    response: Response,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    user.token_version += 1
    db.commit()
    response.delete_cookie("session", path="/")
    return {"ok": True}


@router.delete("/me", status_code=204)
def delete_account(
    body: DeleteAccountIn,
    response: Response,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    if not verify_password(user.password_hash, body.password):
        raise HTTPException(status_code=401, detail="Invalid password")

    user_id = user.id
    db.delete(user)
    db.commit()
    shutil.rmtree(Path(settings.storage_dir) / str(user_id), ignore_errors=True)
    response.delete_cookie("session", path="/")


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(current_user)):
    return user
