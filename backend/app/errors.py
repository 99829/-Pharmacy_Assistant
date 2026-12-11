"""Business errors raised by services.

Services raise these instead of HTTP errors, so the same service works for the
API, the AI agent and scripts. Step 1.8 maps each one to an HTTP status code.
"""


class AppError(Exception):
    """Base class for expected, user-facing errors."""

    status_code = 400

    def __init__(self, message: str, **details: object) -> None:
        super().__init__(message)
        self.message = message
        self.details = details


class NotFoundError(AppError):
    status_code = 404


class ValidationFailedError(AppError):
    status_code = 422


class ConflictError(AppError):
    """The request is valid but clashes with the current state (e.g. not enough stock)."""

    status_code = 409
