"""Optional parts: list them, install one, cancel, turn on or off."""

from __future__ import annotations

import ipaddress
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from redactor.api.errors import http_error
from redactor.parts import store
from redactor.parts.catalogue import PARTS, Part
from redactor.parts.status import PartStatus, all_parts, part_status


class PartsResponse(BaseModel):
    parts: list[PartStatus]


class PartSwitch(BaseModel):
    on: bool


def own_page_on_this_computer(request: Request) -> None:
    """Changing what is installed is for Blackbar's own page, opened on this computer.

    Stricter than the rest of the API, which also accepts other local pages and,
    when the operator opens it up, other computers.
    """
    client = request.client.host if request.client else ""
    host = request.headers.get("host", "").lower()
    origin = urlsplit(request.headers.get("origin", ""))
    same_page = origin.scheme in ("http", "https") and bool(host) and origin.netloc.lower() == host
    if not (same_page and _loopback(client) and _loopback(origin.hostname or "")):
        raise http_error(403, "forbidden_origin", "Parts can be installed only from Blackbar’s own page on this computer.")


def _loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def known_part(name: str) -> Part:
    part = PARTS.get(name)
    if part is None:
        raise http_error(404, "unknown_part", "Blackbar has no such part.")
    return part


router = APIRouter(prefix="/api/v1/parts")
_change = [Depends(own_page_on_this_computer)]


@router.get("", response_model=PartsResponse)
def list_parts(request: Request) -> PartsResponse:
    installer = request.app.state.installer
    if not installer.busy:
        store.recheck()
    return PartsResponse(parts=all_parts(installer))


@router.post("/{name}/install", response_model=PartStatus, dependencies=_change)
def install_part(request: Request, name: str) -> PartStatus:
    part = known_part(name)
    installer = request.app.state.installer
    if part_status(part, installer).state == "missing":
        try:
            installer.start(name)
        except LookupError:
            raise http_error(
                409, "not_available_here", f"Blackbar cannot install {part.title} on this computer."
            ) from None
    return part_status(part, installer)


@router.post("/{name}/cancel", response_model=PartStatus, dependencies=_change)
def cancel_install(request: Request, name: str) -> PartStatus:
    part = known_part(name)
    request.app.state.installer.cancel(name)
    return part_status(part, request.app.state.installer)


@router.post("/{name}/switch", response_model=PartStatus, dependencies=_change)
def switch_part(request: Request, name: str, body: PartSwitch) -> PartStatus:
    part = known_part(name)
    status = part_status(part, request.app.state.installer)
    if not (status.can_turn_on if body.on else status.can_turn_off):
        raise http_error(409, "no_switch", f"{part.title} cannot be turned {'on' if body.on else 'off'} now.")
    store.switch(name, body.on)
    return part_status(part, request.app.state.installer)
