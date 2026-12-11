"""Login, current user, settings and staff users (admin only), and the live admin socket."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Body, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import ERROR_RESPONSES, DbSession
from app.auth import AdminOnly, CurrentUser, Unauthorized, authenticate, create_token, user_from_token
from app.db.enums import AdminRole
from app.db.models import AdminUser
from app.db.session import SessionLocal
from app.errors import ConflictError
from app.events import bus
from app.security import hash_password
from app.services import settings_service

router = APIRouter(tags=["auth & settings"], responses=ERROR_RESPONSES)


class LoginIn(BaseModel):
    email: str
    password: str


class UserOut(BaseModel):
    id: int
    email: str
    name: str
    role: AdminRole
    is_active: bool

    model_config = {"from_attributes": True}


class UserCreate(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=255)
    name: str = Field(min_length=2, max_length=255)
    password: str = Field(min_length=8, max_length=128)
    role: AdminRole = AdminRole.STAFF


@router.post("/api/auth/login")
def login(body: LoginIn, db: DbSession):
    user = authenticate(db, body.email, body.password)
    return {"access_token": create_token(user), "token_type": "bearer", "user": UserOut.model_validate(user)}


@router.get("/api/auth/me", response_model=UserOut)
def me(user: CurrentUser):
    return user


@router.get("/api/admin/settings")
def get_settings_all(db: DbSession, _: CurrentUser) -> dict[str, Any]:
    return settings_service.get_all_settings(db)


@router.put("/api/admin/settings/{key}")
def put_setting(key: str, value: Annotated[Any, Body()], db: DbSession, user: AdminOnly):
    """Body is the new JSON value for this key (validated per key)."""
    saved = settings_service.set_setting(db, key, value, actor_id=user.id)
    db.commit()
    return {"key": key, "value": saved}


@router.get("/api/admin/users", response_model=list[UserOut])
def list_users(db: DbSession, _: AdminOnly):
    return db.scalars(select(AdminUser).order_by(AdminUser.id)).all()


@router.post("/api/admin/users", response_model=UserOut, status_code=201)
def create_user(body: UserCreate, db: DbSession, _: AdminOnly):
    email = body.email.lower()
    if db.scalar(select(AdminUser).where(AdminUser.email == email)):
        raise ConflictError("A user with this email already exists", email=email)
    user = AdminUser(email=email, name=body.name, role=body.role, password_hash=hash_password(body.password))
    db.add(user)
    db.commit()
    return user


@router.websocket("/ws/admin")
async def admin_socket(websocket: WebSocket, token: str = ""):
    """Live dashboard events: order.created, order.flagged, order.status_changed, stock.low."""
    with SessionLocal() as db:
        try:
            user_from_token(db, token)
        except Unauthorized:
            await websocket.close(code=4401)
            return
    await websocket.accept()
    queue = bus.subscribe()
    try:
        while True:
            await websocket.send_json(await queue.get())
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        bus.unsubscribe(queue)
