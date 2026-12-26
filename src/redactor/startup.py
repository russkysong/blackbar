"""What the getting-ready screen shows while `redactor serve` loads."""

from __future__ import annotations

import http.client
import json
import secrets
import threading
import time
from typing import Callable, Literal

Stage = Literal["detection", "parts", "ready"]


class Startup:
    """Loads detection behind an already answering server, one stage at a time."""

    def __init__(self, stage: Stage = "detection") -> None:
        self.stage: Stage = stage

    def run(self, load_detection: Callable[[], object], check_parts: Callable[[], object]) -> None:
        try:
            load_detection()
            self.stage = "parts"
            check_parts()
        finally:
            # A failed check must not keep the user out of the app.
            self.stage = "ready"


def new_instance_id() -> str:
    return secrets.token_hex(8)


def is_blackbar(port: int, instance: str, host: str = "127.0.0.1") -> bool:
    """True when this very Blackbar, not another program, answers on ``port``."""
    connection = http.client.HTTPConnection(host, port, timeout=2)
    try:
        connection.request("GET", "/api/v1/health")
        body = json.loads(connection.getresponse().read(4096))
        return body.get("app") == "blackbar" and body.get("instance") == instance
    except (OSError, ValueError, AttributeError, http.client.HTTPException):
        return False
    finally:
        connection.close()


def when_answering(
    port: int,
    instance: str,
    then: Callable[[], object],
    stopped: threading.Event,
    host: str = "127.0.0.1",
    timeout: float = 60.0,
) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and not stopped.is_set():
        if is_blackbar(port, instance, host):
            then()
            return
        stopped.wait(0.1)
