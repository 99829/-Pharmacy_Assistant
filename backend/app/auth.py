"""Logins -> JWT.

- Staff (dashboard): email + password, token type "staff".
- Pharmacies (chat app): phone number, token type "pharmacy".
Each side rejects the other's tokens, so a pharmacy can never reach the admin API.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Annotated

import jwt
from fastapi import Depends, Header, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.enums import AdminRole
from app.db.models import AdminUser, Pharmacy, utcnow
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
    return _encode({"sub": str(user.id), "role": user.role, "typ": "staff"})


def create_pharmacy_token(pharmacy: Pharmacy) -> str:
    return _encode({"sub": str(pharmacy.id), "typ": "pharmacy"})


def _encode(claims: dict) -> str:
    claims["exp"] = utcnow() + timedelta(hours=TOKEN_HOURS)
    return jwt.encode(claims, get_settings().secret_key.get_secret_value(), algorithm=ALGORITHM)


def _decode(token: str | None, typ: str) -> dict:
    if not token:
        raise Unauthorized("Please log in")
    try:
        payload = jwt.decode(token, get_settings().secret_key.get_secret_value(), algorithms=[ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise Unauthorized("Session expired, please log in again") from None
    except jwt.InvalidTokenError:
        raise Unauthorized("Invalid token") from None
    # Both kinds of token use numeric ids: without this check, pharmacy #1 could pass as admin #1.
    if payload.get("typ", "staff") != typ:
        raise Unauthorized("Wrong kind of login for this page")
    return payload


def user_from_token(db: Session, token: str | None) -> AdminUser:
    payload = _decode(token, "staff")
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
    return user_from_token(db, _bearer(authorization) or token)


def pharmacy_from_token(db: Session, token: str | None) -> Pharmacy:
    pharmacy = db.get(Pharmacy, int(_decode(token, "pharmacy")["sub"]))
    if pharmacy is None or not pharmacy.is_active:
        raise Unauthorized("Pharmacy not found or inactive")
    return pharmacy


def _bearer(authorization: str | None) -> str | None:
    return authorization[7:] if authorization and authorization.lower().startswith("bearer ") else None


def get_current_pharmacy(
    db: Annotated[Session, Depends(get_db)],
    authorization: Annotated[str | None, Header()] = None,
) -> Pharmacy:
    return pharmacy_from_token(db, _bearer(authorization))


def require_admin(user: Annotated[AdminUser, Depends(get_current_user)]) -> AdminUser:
    if user.role != AdminRole.ADMIN:
        raise Forbidden("Only admins can do this")
    return user


CurrentUser = Annotated[AdminUser, Depends(get_current_user)]
AdminOnly = Annotated[AdminUser, Depends(require_admin)]
CurrentPharmacy = Annotated[Pharmacy, Depends(get_current_pharmacy)]
