"""Detector protocol implemented by every detection layer."""

from __future__ import annotations

from typing import Protocol

from redactor.models import TextSpan


class Detector(Protocol):
    """A detection layer over the canonical document string.

    Implementations must return spans whose (start, end) index into exactly
    the string they were given, and whose text equals text[start:end].
    """

    name: str

    def detect(self, text: str) -> list[TextSpan]: ...
