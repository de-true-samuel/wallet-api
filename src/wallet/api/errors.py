"""The one place where exceptions become RFC 9457 problem+json responses."""

from typing import Any

import structlog
from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from wallet.core.errors import DomainError, problem_body, problem_from_error

log = structlog.get_logger(__name__)
PROBLEM_JSON = "application/problem+json"


def problem_response(
    body: dict[str, Any], headers: dict[str, str] | None = None
) -> JSONResponse:
    request_id = structlog.contextvars.get_contextvars().get("request_id")
    if request_id:
        body = {**body, "request_id": request_id}
    return JSONResponse(
        status_code=body["status"], content=body, media_type=PROBLEM_JSON, headers=headers
    )


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(DomainError)
    async def _domain(request: Request, exc: DomainError) -> JSONResponse:
        return problem_response(problem_from_error(exc, request.url.path), exc.headers)

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        # Drop `input`/`ctx`: they can echo secrets (passwords) and aren't JSON-safe.
        errors = [
            {"loc": list(e["loc"]), "msg": e["msg"], "type": e["type"]}
            for e in jsonable_encoder(exc.errors())
        ]
        return problem_response(
            problem_body(
                422, "VALIDATION_ERROR", "Request validation failed",
                "One or more fields are invalid.", request.url.path, errors=errors,
            )
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}.get(exc.status_code, "HTTP_ERROR")
        return problem_response(
            problem_body(
                exc.status_code, code, str(exc.detail), instance=request.url.path
            ),
            dict(exc.headers) if exc.headers else None,
        )

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        log.exception("unhandled_error", path=request.url.path)
        return problem_response(
            problem_body(
                500, "INTERNAL_ERROR", "Internal server error",
                "Something went wrong; quote the request_id when reporting it.",
                request.url.path,
            )
        )
