"""Business errors raised by services, and the one place they become HTTP responses.

Services raise these instead of HTTP errors, so the same service works for the
API, the AI agent and scripts. Every error response has the same JSON shape:

    {"error": {"code": "INSUFFICIENT_STOCK", "message": "...", "details": {...}}}
"""

import logging

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

log = logging.getLogger(__name__)


class AppError(Exception):
    """Base class for expected, user-facing errors."""

    status_code = 400
    code = "BAD_REQUEST"

    def __init__(self, message: str, **details: object) -> None:
        super().__init__(message)
        self.message = message
        self.details = details


class NotFoundError(AppError):
    status_code = 404
    code = "NOT_FOUND"


class ValidationFailedError(AppError):
    status_code = 422
    code = "VALIDATION_FAILED"


class ConflictError(AppError):
    """The request is valid but clashes with the current state."""

    status_code = 409
    code = "CONFLICT"


class InsufficientStockError(ConflictError):
    code = "INSUFFICIENT_STOCK"


class RateLimitedError(AppError):
    status_code = 429
    code = "RATE_LIMITED"


class InvalidTransitionError(ConflictError):
    code = "INVALID_TRANSITION"


def error_response(status: int, code: str, message: str, details: object = None) -> JSONResponse:
    body = {"code": code, "message": message, "details": details or {}}
    return JSONResponse(status_code=status, content=jsonable_encoder({"error": body}))


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError) -> JSONResponse:
        return error_response(exc.status_code, exc.code, exc.message, exc.details)

    @app.exception_handler(RequestValidationError)
    async def _bad_request(_: Request, exc: RequestValidationError) -> JSONResponse:
        fields = [
            {"field": ".".join(str(p) for p in e["loc"] if p != "body"), "problem": e["msg"]}
            for e in exc.errors()
        ]
        return error_response(422, "VALIDATION_FAILED", "The request has invalid fields",
                              {"fields": fields})

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}.get(exc.status_code, "HTTP_ERROR")
        return error_response(exc.status_code, code, str(exc.detail))

    @app.exception_handler(Exception)
    async def _crash(request: Request, exc: Exception) -> JSONResponse:
        # Full stack trace goes to the server log, never to the client.
        log.exception("Unhandled error on %s %s", request.method, request.url.path)
        return error_response(500, "INTERNAL_ERROR", "Something went wrong on our side")
