import os

import pytest

from redactor.config import get_settings
from redactor.office import convert,proof_backends


@pytest.fixture(autouse=True)
def settings_cache():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.mark.parametrize('use_path',[True,False])
def test_explicit_chromium_override_avoids_installed_app(tmp_path,monkeypatch,use_path):
    helper=tmp_path/'private-chromium';helper.write_text('#!/bin/sh\nexit 0\n');helper.chmod(0o700)
    monkeypatch.setenv('PATH',str(tmp_path))
    monkeypatch.setenv('REDACTOR_CHROMIUM_BIN',str(helper) if use_path else helper.name)
    assert proof_backends._chromium_bin()==str(helper)


def test_missing_explicit_chromium_never_falls_back_to_installed_app(tmp_path,monkeypatch):
    installed=tmp_path/'installed-chromium';installed.write_text('installed')
    monkeypatch.setattr(proof_backends,'_CHROMIUM_CANDIDATES',(str(installed),))
    monkeypatch.setenv('REDACTOR_CHROMIUM_BIN',str(tmp_path/'missing-chromium'))
    assert proof_backends._chromium_bin() is None


def test_office_helper_cannot_rewrite_signed_bundled_python_bytecode(monkeypatch):
    monkeypatch.setenv('PYTHONDONTWRITEBYTECODE','0')
    assert convert._soffice_env()['PYTHONDONTWRITEBYTECODE']=='1'
    assert os.environ['PYTHONDONTWRITEBYTECODE']=='0'
