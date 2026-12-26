"""The address users are told to open is the server's default port."""

import re
from pathlib import Path

import pytest

from redactor.config import Settings

ROOT = Path(__file__).resolve().parents[1]
PORT = Settings.model_fields["port"].default


@pytest.mark.parametrize("path", ["README.md", "docs/INSTALL.md"])
def test_install_steps_name_the_default_port(path):
    text = (ROOT / path).read_text(encoding="utf-8")
    assert {int(p) for p in re.findall(r"127\.0\.0\.1:(\d+)", text)} == {PORT}
