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
from app.db import get_db
from app.models import User
from app.schemas import LoginIn, SignupIn, UserOut

router = APIRouter(prefix="/api/auth", tags=["auth"])

# shortcut: per-process counters; move to Redis if the API runs more than one process.
MAX_FAILURES = 5
FAILURE_WINDOW_SECONDS = 15 * 60
FAILURES: dict[str, tuple[int, float]] = {}


def _failure_key(request: Request, email: str) -> str:
    host = request.client.host if request.client else "unknown"
    return f"{email}|{host}"


def _record_failure(key: str) -> None:
    count, first = FAILURES.get(key, (0, monotonic()))
    if monotonic() - first > FAILURE_WINDOW_SECONDS:
        count, first = 0, monotonic()
    FAILURES[key] = (count + 1, first)


def _is_locked(key: str) -> bool:
    count, first = FAILURES.get(key, (0, 0.0))
    if count < MAX_FAILURES:
        return False
    if monotonic() - first > FAILURE_WINDOW_SECONDS:
        del FAILURES[key]
        return False
    return True


@router.post("/signup", response_model=UserOut, status_code=201)
def signup(body: SignupIn, response: Response, db: Session = Depends(get_db)):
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
    if _is_locked(key):
        raise HTTPException(
            status_code=429, detail="Too many failed attempts. Try again later."
        )

    user = db.scalar(select(User).where(User.email == email))
    if user is None:
        verify_password(DUMMY_HASH, body.password)
        _record_failure(key)
        raise HTTPException(status_code=401, detail="Invalid email or password")
    if not verify_password(user.password_hash, body.password):
        _record_failure(key)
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
