"""Unified API error envelope.

Every HTTP error body is:

    {"detail": {"code": "<machine_code>", "message": "<human text>", ...}}

Extra keys (e.g. ``leaks``) are preserved on the detail object. String-only
``HTTPException`` details from routes are normalized by the app-level handler
so callers never see a bare string ``detail``.
"""

from __future__ import annotations

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

_STATUS_CODES = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    409: "conflict",
    413: "payload_too_large",
    422: "unprocessable",
    500: "internal_error",
}


def default_code(status: int) -> str:
    return _STATUS_CODES.get(status, f"http_{status}")


def error_detail(code: str, message: str, **extra) -> dict:
    """Build a detail object. Includes both ``message`` and ``detail`` (same
    text) so older clients that read ``detail.detail`` keep working."""
    body = {"code": code, "message": message, "detail": message}
    body.update(extra)
    return body


def http_error(status: int, code: str, message: str, **extra) -> HTTPException:
    return HTTPException(status_code=status, detail=error_detail(code, message, **extra))


def normalize_detail(status: int, detail) -> dict:
    """Normalize any HTTPException.detail into the unified envelope object."""
    if isinstance(detail, dict):
        code = detail.get("code") or default_code(status)
        message = detail.get("message")
        if message is None:
            message = detail.get("detail")
        if message is None:
            message = code
        message = str(message)
        out = {"code": str(code), "message": message, "detail": message}
        for key, value in detail.items():
            if key in ("code", "message", "detail"):
                continue
            out[key] = value
        return out
    return error_detail(default_code(status), str(detail))


async def http_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": normalize_detail(exc.status_code, exc.detail)},
    )
