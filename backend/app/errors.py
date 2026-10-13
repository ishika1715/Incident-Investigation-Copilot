"""Application errors and the handlers that turn them into safe JSON responses.

No handler ever returns a traceback, exception repr or filesystem path.
"""

import logging
from dataclasses import asdict, dataclass

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

logger = logging.getLogger("app.errors")

MAX_REPORTED_ERRORS = 100


@dataclass(frozen=True)
class RecordError:
    """A problem with one record (1-based position in the file) or, if ``record`` is None, the whole file."""

    message: str
    record: int | None = None
    field: str | None = None


class AppError(Exception):
    status_code = status.HTTP_400_BAD_REQUEST

    def __init__(self, detail: str, errors: list[RecordError] | None = None) -> None:
        super().__init__(detail)
        self.detail = detail
        self.errors = errors or []

    def to_body(self) -> dict:
        body: dict = {"detail": self.detail}
        if self.errors:
            body["error_count"] = len(self.errors)
            body["errors"] = [asdict(e) for e in self.errors[:MAX_REPORTED_ERRORS]]
        return body


class NotFoundError(AppError):
    status_code = status.HTTP_404_NOT_FOUND


class InvalidRequestError(AppError):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT


class ImportValidationError(AppError):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT


class PayloadTooLargeError(AppError):
    status_code = status.HTTP_413_CONTENT_TOO_LARGE


class UnsupportedMediaTypeError(AppError):
    status_code = status.HTTP_415_UNSUPPORTED_MEDIA_TYPE


async def _app_error_handler(_request: Request, exc: AppError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content=exc.to_body())


async def _request_validation_handler(_request: Request, exc: RequestValidationError) -> JSONResponse:
    # FastAPI's default body echoes the rejected input back; report location and reason only.
    errors = [
        {
            "location": ".".join(str(part) for part in err.get("loc", ())),
            "message": str(err.get("msg", "invalid value")).removeprefix("Value error, "),
        }
        for err in exc.errors()
    ]
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content={"detail": "Request validation failed", "errors": errors},
    )


async def _unhandled_error_handler(_request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled error", exc_info=exc)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"detail": "Internal server error"},
    )


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, _app_error_handler)
    app.add_exception_handler(RequestValidationError, _request_validation_handler)
    app.add_exception_handler(Exception, _unhandled_error_handler)
