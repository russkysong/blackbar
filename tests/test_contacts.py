"""Phones, e-mails and profile links as people really write them."""
import pytest

from redactor.detection.contacts import ContactDetector
from redactor.detection.engine import build_engine

ENGINE = build_engine("deterministic")


@pytest.mark.parametrize("text, value", [
    ("Tel 0151.496.0733", "0151.496.0733"),
    ("ring me on o7700 900123", "7700 900123"),
    ("+44 (0)20 7946 0958", "+44 (0)20 7946 0958"),
    ("0044 20 7946 0958", "0044 20 7946 0958"),
    ("(555) 010-4477 x203", "(555) 010-4477 x203"),
    ("ext. 4471, direct 555-0144", "555-0144"),
    ("전화 공일공-1234-5678", "1234-5678"),
    ("010 - 1234 - 5678", "010 - 1234 - 5678"),
    ("+82 10 1234 5678", "+82 10 1234 5678"),
    ("82-10-1234-5678", "82-10-1234-5678"),
    ("(02) 312-4567", "(02) 312-4567"),
    ("０９０－１２３４－５６７８", "０９０－１２３４－５６７８"),
    ("+81 90-1234-5678", "+81 90-1234-5678"),
    ("0120-444-113", "0120-444-113"),
    ("8 (916) 123-45-67", "8 (916) 123-45-67"),
    ("8-916-123-45-67", "8-916-123-45-67"),
    ("+7(495)123-45-67 доб. 12", "+7(495)123-45-67"),
    ("margaret dot kearney at example dot com", "margaret dot kearney at example dot com"),
    ("margaret.kearney (at) example.com", "margaret.kearney (at) example.com"),
    ("m.kearney[at]example.org", "m.kearney[at]example.org"),
    ("kearney @ example.com", "kearney @ example.com"),
    ("메일은 hong123골뱅이naver.com", "hong123골뱅이naver.com"),
    ("почта: ivanov собака mail.ru", "ivanov собака mail.ru"),
    ("tanaka＠example.jp", "tanaka＠example.jp"),
    ("https://www.facebook.com/siobhan.kearney.9", "siobhan.kearney.9"),
    ("linkedin.com/in/theodore-vance-1a2b", "theodore-vance-1a2b"),
    ("https://instagram.com/tamsin_h", "tamsin_h"),
    ("t.me/ivan_moroz88", "ivan_moroz88"),
    ("open.kakao.com/o/sAbC1234", "sAbC1234"),
    ("https://vk.com/id12345678", "id12345678"),
    ("https://blog.naver.com/hong1234", "hong1234"),
    ("IP 192.168.14.23 logged in", "192.168.14.23"),
    ("MAC 00:1A:2B:3C:4D:5E", "00:1A:2B:3C:4D:5E"),
    ("IMEI 490154203237518", "490154203237518"),
    ("ip: 2001:db8::ff00:42:8329", "2001:db8::ff00:42:8329"),
    ("sort code 20-00-00 account 55779911", "55779911"),
    ("PayPal: siobhan.k@example.com", "siobhan.k@example.com"),
    ("wallet bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq", "bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq"),
    ("0x71C7656EC7ab88b098defB751B7401B5f6d8976F", "0x71C7656EC7ab88b098defB751B7401B5f6d8976F"),
    ("Мой телефон 89161234567, звоните", "89161234567"),
])
def test_found(text, value):
    text = f"Please note: {text} for the file."
    covered = {i for s in ENGINE.detect(text) for i in range(s.start, s.end)}
    assert "".join(c for i, c in enumerate(value) if c.isalnum() and text.index(value) + i not in covered) == ""


@pytest.mark.parametrize("text", [
    "Look at example dot com. We met at noon at Acme. Size 10 x 20, 5 x203. Room at the inn dot matrix.",
    "Version 0012 34 is out. Part 8 912 is missing. Order 100-2000 pieces. Pages 120-1355.",
    "npm install react @ latest. Import x from 'pkg @ 1.2.com'. See t.met/abc and at.me.",
])
def test_left_alone(text):
    assert [s.text for s in ContactDetector().detect(text)] == []
