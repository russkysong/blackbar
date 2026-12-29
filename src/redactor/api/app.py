"""FastAPI application factory.

Serves the API under /api/v1 and, when a production build exists, the React
frontend from frontend/dist at / (routes win over the static mount).
"""

from __future__ import annotations

import hmac
import ipaddress
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from redactor import __version__
from redactor.api.errors import error_detail, http_exception_handler
from redactor.api.parts import router as parts_router
from redactor.api.routes import router
from redactor.config import get_settings
from redactor.parts.installer import Installer
from redactor.session.store import SessionStore
from redactor.startup import Startup, new_instance_id

FRONTEND_DIST = Path(__file__).resolve().parents[3] / "frontend" / "dist"

_CSP = (
    "default-src 'self'; "
    # The built bundle is fully hashed (Vite): no inline <script> or <style>
    # in dist/index.html, so unsafe-inline is not needed in production. React
    # renders inline style attributes at runtime, which CSP does not gate.
    "script-src 'self'; "
    "style-src 'self'; "
    "img-src 'self' blob: data:; "
    "font-src 'self'; "
    "connect-src 'self'; "
    "frame-ancestors 'none'; "
    "base-uri 'self'"
)

# The start page is a local file, so the browser hides every answer from it except
# a picture's size. Only Blackbar serves this one; no code from the port is run.
_HERE_PICTURE = '<svg xmlns="http://www.w3.org/2000/svg" width="231" height="75"/>'

_FRAMEABLE_PDF_CSP = _CSP.replace("frame-ancestors 'none';", "frame-ancestors 'self';")


def _allows_query_token(path: str) -> bool:
    """Permit query auth only for browser-loaded files that cannot send headers."""
    if not path.startswith("/api/v1/documents/"):
        return False
    return path.endswith(
        (
            "/file",
            "/preview.pdf",
            "/export/redacted.pdf",
            "/export/manifest.json",
            "/export/receipt.json",
            "/export/legend.json",
        )
    ) or "/export/censored." in path


def _hostname(authority: str) -> str | None:
    """Hostname of a ``host[:port]`` value, or None when it cannot be parsed."""
    try:
        return urlsplit("//" + authority).hostname
    except ValueError:
        return None


def _ip(hostname: str):
    try:
        return ipaddress.ip_address(hostname)
    except ValueError:
        return None


def _is_loopback_name(hostname: str) -> bool:
    if hostname == "localhost" or hostname.endswith(".localhost"):
        return True
    address = _ip(hostname)
    return address is not None and address.is_loopback


def _host_allowed(host_header: str) -> bool:
    """Serve loopback names and IP literals only.

    A web page can point its own DNS name at 127.0.0.1 (DNS rebinding) and
    would then be same-origin with this server. Its requests still carry that
    DNS name in ``Host``, so any name that is not local is refused. An IP
    literal cannot be rebound, which keeps ``--host 0.0.0.0`` usable by address.
    """
    hostname = _hostname(host_header) if host_header else None
    if not hostname:
        return False
    return _is_loopback_name(hostname) or _ip(hostname) is not None


def _origin_allowed(origin: str, host_header: str) -> bool:
    """A page may call the API only if it is local or served by this server."""
    try:
        parts = urlsplit(origin)
        hostname = parts.hostname
    except ValueError:
        return False
    if not hostname:
        return False  # "null" and other opaque origins
    return _is_loopback_name(hostname) or parts.netloc.lower() == host_header.lower()


def _refusal(request) -> tuple[str, str] | None:
    host = request.headers.get("host", "")
    if not _host_allowed(host):
        return "forbidden_host", "this server only answers local addresses"
    origin = request.headers.get("origin")
    if (
        origin is not None
        and request.url.path.startswith("/api/v1/")
        and not _origin_allowed(origin, host)
    ):
        return "forbidden_origin", "requests from other sites are not accepted"
    return None


def create_app(sessions_dir: Path | None = None, app_token: str | None = None) -> FastAPI:
    app = FastAPI(title="Blackbar", version=__version__)
    app.state.store = SessionStore(sessions_dir or get_settings().sessions_dir)
    app.state.app_token = app_token
    app.state.address = None
    app.state.installer = Installer()
    app.state.instance = new_instance_id()
    app.state.startup = Startup("ready")
    app.add_exception_handler(HTTPException, http_exception_handler)
    if app_token:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=[
                "tauri://localhost",
                "http://tauri.localhost",
                "https://tauri.localhost",
                "http://localhost:1420",
            ],
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=["x-blackbar-token", "content-type"],
        )

    @app.middleware("http")
    async def security_headers(request, call_next):
        refusal = _refusal(request)
        if refusal:
            return JSONResponse(
                {"detail": error_detail(*refusal)},
                status_code=403,
                headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"},
            )
        expected = app.state.app_token
        if (
            expected
            and request.method != "OPTIONS"
            and request.url.path.startswith("/api/v1/")
            and request.url.path != "/api/v1/health"
        ):
            provided = request.headers.get("x-blackbar-token")
            if not provided and _allows_query_token(request.url.path):
                provided = request.query_params.get("bb_token")
            if not provided or not hmac.compare_digest(provided, expected):
                return JSONResponse(
                    {"detail": error_detail("unauthorized", "unauthorized")},
                    status_code=401,
                )
        response = await call_next(request)
        csp = _FRAMEABLE_PDF_CSP if request.url.path.endswith("/preview.pdf") else _CSP
        response.headers["Content-Security-Policy"] = csp
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        if request.url.path.startswith("/api/v1/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/api/v1/health")
    def health() -> dict:
        return {
            "status": "ok",
            "version": __version__,
            "app": "blackbar",
            "instance": app.state.instance,
            "stage": app.state.startup.stage,
        }

    @app.get("/blackbar-here.svg", include_in_schema=False)
    def here() -> Response:
        return Response(_HERE_PICTURE, media_type="image/svg+xml", headers={"Cache-Control": "no-store"})

    app.include_router(router)
    app.include_router(parts_router)

    if FRONTEND_DIST.is_dir():
        app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="frontend")

    return app
