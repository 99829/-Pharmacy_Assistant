from datetime import date
from typing import Annotated, TypeVar

from fastapi import Depends, Query
from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.db.session import SessionLocal, get_db
from app.schemas.common import ErrorResponse, Page, PageParams

T = TypeVar("T")


def get_session_factory():
    """Sessions for background work (after the request's own session is closed)."""
    return SessionLocal


def get_today() -> date:
    """Business date. A dependency so tests can pin it."""
    return date.today()


DbSession = Annotated[Session, Depends(get_db)]
Today = Annotated[date, Depends(get_today)]
Paging = Annotated[PageParams, Query()]

# Documented in /docs on every admin route.
ERROR_RESPONSES = {code: {"model": ErrorResponse} for code in (404, 409, 422)}


def paginate_query(db: Session, query: Select, page: PageParams) -> tuple[list, int]:
    total = db.scalar(select(func.count()).select_from(query.order_by(None).subquery()))
    rows = db.scalars(query.limit(page.limit).offset(page.offset)).all()
    return list(rows), total


def paginate_list(items: list[T], page: PageParams) -> Page[T]:
    return Page(items=items[page.offset : page.offset + page.limit], total=len(items),
                limit=page.limit, offset=page.offset)
