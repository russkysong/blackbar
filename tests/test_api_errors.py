"""Unit tests for the unified API error envelope."""

from redactor.api.errors import default_code, error_detail, normalize_detail


def test_error_detail_has_code_message_and_legacy_detail():
    d = error_detail("scanned_pages", "Pages look scanned.", leaks=["p1"])
    assert d["code"] == "scanned_pages"
    assert d["message"] == "Pages look scanned."
    assert d["detail"] == d["message"]
    assert d["leaks"] == ["p1"]


def test_normalize_string_detail():
    d = normalize_detail(404, "unknown document abc")
    assert d["code"] == "not_found"
    assert d["message"] == "unknown document abc"


def test_normalize_dict_with_detail_key_only():
    d = normalize_detail(409, {"code": "no_redactions", "detail": "nothing accepted"})
    assert d["code"] == "no_redactions"
    assert d["message"] == "nothing accepted"
    assert d["detail"] == "nothing accepted"


def test_normalize_dict_prefers_message():
    d = normalize_detail(
        409,
        {"code": "verification_failed", "message": "blocked", "detail": "old", "leaks": ["x"]},
    )
    assert d["message"] == "blocked"
    assert d["leaks"] == ["x"]


def test_default_codes():
    assert default_code(401) == "unauthorized"
    assert default_code(413) == "payload_too_large"
    assert default_code(418) == "http_418"
