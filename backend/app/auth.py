"""Staff login: email + password -> JWT. Dependencies protect the admin API."""

from __future__ import annotations

from datetime import timedelta
from typing import Annotated

import jwt
from fastapi import Depends, Header, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.enums import AdminRole
from app.db.models import AdminUser, utcnow
from app.db.session import get_db
from app.errors import AppError
from app.security import verify_password

ALGORITHM = "HS256"
TOKEN_HOURS = 12


class Unauthorized(AppError):
    status_code = 401
    code = "UNAUTHORIZED"


class Forbidden(AppError):
    status_code = 403
    code = "FORBIDDEN"


def create_token(user: AdminUser) -> str:
    payload = {"sub": str(user.id), "role": user.role, "exp": utcnow() + timedelta(hours=TOKEN_HOURS)}
    return jwt.encode(payload, get_settings().secret_key.get_secret_value(), algorithm=ALGORITHM)


def user_from_token(db: Session, token: str | None) -> AdminUser:
    if not token:
        raise Unauthorized("Please log in")
    try:
        payload = jwt.decode(token, get_settings().secret_key.get_secret_value(), algorithms=[ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise Unauthorized("Session expired, please log in again") from None
    except jwt.InvalidTokenError:
        raise Unauthorized("Invalid token") from None
    user = db.get(AdminUser, int(payload["sub"]))
    if user is None or not user.is_active:
        raise Unauthorized("User not found or disabled")
    return user


def authenticate(db: Session, email: str, password: str) -> AdminUser:
    user = db.scalar(select(AdminUser).where(AdminUser.email == email.strip().lower()))
    if user is None or not user.is_active or not verify_password(password, user.password_hash):
        raise Unauthorized("Wrong email or password")
    return user


def get_current_user(
    db: Annotated[Session, Depends(get_db)],
    authorization: Annotated[str | None, Header()] = None,
    token: Annotated[str | None, Query(include_in_schema=False)] = None,  # for CSV download links
) -> AdminUser:
    bearer = authorization[7:] if authorization and authorization.lower().startswith("bearer ") else None
    return user_from_token(db, bearer or token)


def require_admin(user: Annotated[AdminUser, Depends(get_current_user)]) -> AdminUser:
    if user.role != AdminRole.ADMIN:
        raise Forbidden("Only admins can do this")
    return user


CurrentUser = Annotated[AdminUser, Depends(get_current_user)]
AdminOnly = Annotated[AdminUser, Depends(require_admin)]
