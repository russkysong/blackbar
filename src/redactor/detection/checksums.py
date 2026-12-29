"""Checksum and validity tests for identifier recognizers.

Validation logic adapted from Microsoft Presidio (https://github.com/microsoft/presidio),
MIT license. Each function takes the matched surface text (separators allowed)
and returns True when the value is structurally valid — used as `_Rule.validator`
so only checksum-passing matches are emitted.
"""

from __future__ import annotations

import hashlib
import re

_NON_DIGIT = re.compile(r"[^\d]")
_NON_ALNUM = re.compile(r"[^0-9A-Za-z]")

# IBAN length per ISO 13616 country code (the common set; unknown codes fail).
_IBAN_LENGTHS = {
    "AD": 24, "AE": 23, "AL": 28, "AT": 20, "AZ": 28, "BA": 20, "BE": 16,
    "BG": 22, "BH": 22, "BR": 29, "CH": 21, "CR": 22, "CY": 28, "CZ": 24,
    "DE": 22, "DK": 18, "DO": 28, "EE": 20, "ES": 24, "FI": 18, "FO": 18,
    "FR": 27, "GB": 22, "GE": 22, "GI": 23, "GL": 18, "GR": 27, "GT": 28,
    "HR": 21, "HU": 28, "IE": 22, "IL": 23, "IS": 26, "IT": 27, "JO": 30,
    "KW": 30, "KZ": 20, "LB": 28, "LI": 21, "LT": 20, "LU": 20, "LV": 21,
    "MC": 27, "MD": 24, "ME": 22, "MK": 19, "MR": 27, "MT": 31, "MU": 30,
    "NL": 18, "NO": 15, "PK": 24, "PL": 28, "PS": 29, "PT": 25, "QA": 29,
    "RO": 24, "RS": 22, "SA": 24, "SE": 24, "SI": 19, "SK": 24, "SM": 27,
    "TN": 24, "TR": 26, "UA": 29, "VG": 24, "XK": 20,
}

_BASE58_ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def _digits(s: str) -> str:
    return _NON_DIGIT.sub("", s)


def luhn_ok(s: str) -> bool:
    """Luhn mod-10 over the digits; 13-19 digits (payment card lengths)."""
    d = _digits(s)
    if not 13 <= len(d) <= 19:
        return False
    total = 0
    for i, ch in enumerate(reversed(d)):
        n = int(ch)
        if i % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def iban_ok(s: str) -> bool:
    """ISO 13616: country length table + mod-97 == 1 after rearrangement."""
    v = _NON_ALNUM.sub("", s).upper()
    if len(v) < 15 or not v[:2].isalpha() or not v[2:4].isdigit():
        return False
    expected = _IBAN_LENGTHS.get(v[:2])
    if expected is None or len(v) != expected:
        return False
    rearranged = v[4:] + v[:4]
    numeric = "".join(str(int(c, 36)) for c in rearranged)
    return int(numeric) % 97 == 1


def aba_ok(s: str) -> bool:
    """ABA routing number: 9 digits, 3-7-1 weighted checksum mod 10 == 0."""
    d = _digits(s)
    if len(d) != 9 or d == "000000000":
        return False
    weights = (3, 7, 1, 3, 7, 1, 3, 7, 1)
    return sum(w * int(c) for w, c in zip(weights, d)) % 10 == 0


def ssn_ok(s: str) -> bool:
    """SSA validity rules: area not 000/666/9xx, group not 00, serial not 0000."""
    d = _digits(s)
    if len(d) != 9 or len(set(d)) == 1:
        return False
    area, group, serial = d[:3], d[3:5], d[5:]
    if area == "000" or area == "666" or area >= "900":
        return False
    return group != "00" and serial != "0000"


def itin_ok(s: str) -> bool:
    """ITIN: area 9xx with IRS-assigned group ranges 70-88, 90-92, 94-99."""
    d = _digits(s)
    if len(d) != 9 or d[0] != "9":
        return False
    group = int(d[3:5])
    if not (70 <= group <= 88 or 90 <= group <= 92 or 94 <= group <= 99):
        return False
    return d[5:] != "0000"


_KR_RRN_FRN_WEIGHTS = (2, 3, 4, 5, 6, 7, 8, 9, 2, 3, 4, 5)

# Presidio KrDriverLicenseRecognizer regional codes (MIT).
_KR_DRIVER_REGION_CODES = frozenset(
    {
        "11", "12", "13", "14", "15", "16", "17", "18", "19", "20",
        "21", "22", "23", "24", "25", "26", "28",
    }
)

# Korean passport: current M123A4567 / previous M12345678 (Presidio KrPassportRecognizer).
_KR_PASSPORT_RE = re.compile(
    r"^[MmSsRrOoDd](?:\d{3}[A-Za-z]\d{4}|\d{8})$"
)


def _korean_rn_digit_sum(d: str) -> int:
    return sum(int(ch) * w for ch, w in zip(d[:12], _KR_RRN_FRN_WEIGHTS))


def korean_rrn_birth_ok(s: str) -> bool:
    """True when YYMMDD + gender digit encode a real calendar date.

    Used for post-Oct-2020 RRN/FRN cards whose trailing serial is random and
    no longer carries a public checksum (Presidio returns None rather than
    False in that case). Rejects impossible months/days.
    """
    from datetime import date, timedelta

    d = _digits(s)
    if len(d) != 13 or d[6] not in "12345678":
        return False
    yy, mm, dd = int(d[0:2]), int(d[2:4]), int(d[4:6])
    century = 1900 if d[6] in "1256" else 2000
    year = century + yy
    try:
        birth = date(year, mm, dd)
    except ValueError:
        return False
    # Allow a short lookahead for newborns on year-boundary documents.
    return date(1900, 1, 1) <= birth <= date.today() + timedelta(days=366)


def korean_resident_id_ok(s: str) -> bool:
    """Checksum for Korean RRN (성별코드 1–4). Presidio KrRrnRecognizer (MIT)."""
    d = _digits(s)
    if len(d) != 13 or d[6] not in "1234":
        return False
    expected = (11 - _korean_rn_digit_sum(d) % 11) % 10
    return int(d[-1]) == expected


def korean_foreigner_id_ok(s: str) -> bool:
    """Checksum for Korean FRN (성별코드 5–8). Presidio KrFrnRecognizer (MIT).

    Uses ``(13 - sum % 11) % 10`` — distinct from the RRN formula.
    """
    d = _digits(s)
    if len(d) != 13 or d[6] not in "5678":
        return False
    expected = (13 - _korean_rn_digit_sum(d) % 11) % 10
    return int(d[-1]) == expected


def korean_resident_or_foreigner_plausible(s: str) -> bool:
    """Accept checksum-valid IDs, or post-2020 random-serial shapes with a
    valid birth date (hyphenated 13-digit RRN/FRN form)."""
    d = _digits(s)
    if len(d) != 13 or d[6] not in "12345678":
        return False
    if d[6] in "1234" and korean_resident_id_ok(s):
        return True
    if d[6] in "5678" and korean_foreigner_id_ok(s):
        return True
    return korean_rrn_birth_ok(s)


def korean_driver_license_ok(s: str) -> bool:
    """12-digit Korean driver license with a known regional code prefix."""
    d = _digits(s)
    if len(d) != 12 or not d.isdigit():
        return False
    return d[:2] in _KR_DRIVER_REGION_CODES


def korean_passport_ok(s: str) -> bool:
    """Korean passport number shape (current or previous format)."""
    return bool(_KR_PASSPORT_RE.fullmatch(s.strip()))


def korean_business_reg_ok(s: str) -> bool:
    """Checksum for Korean business registration numbers (사업자등록번호).

    10 digits, often written ``AAA-BB-CCCCC``. Algorithm matches the NTS /
    microsoft/presidio ``KrBrnRecognizer`` and Marker-Inc-Korea/ko-pii
    validators (MIT). Rejects the all-zero placeholder.
    """
    d = _digits(s)
    if len(d) != 10 or not d.isdigit() or d == "0000000000":
        return False
    weights = (1, 3, 7, 1, 3, 7, 1, 3, 5)
    total = sum(int(ch) * w for ch, w in zip(d[:9], weights))
    total += (int(d[8]) * 5) // 10
    return (10 - total % 10) % 10 == int(d[9])


def ipv4_ok(s: str) -> bool:
    """Four dot-separated octets, each 0-255, no leading port/extra parts."""
    parts = s.split(".")
    if len(parts) != 4:
        return False
    for p in parts:
        if not p.isdigit() or len(p) > 3 or int(p) > 255:
            return False
    return True


def ipv6_plausible(s: str) -> bool:
    """Cheap IPv6 plausibility: hex groups with ≥2 colons and either a hex
    letter or '::' — rejects clock times like 12:30:45."""
    if s.count(":") < 2:
        return False
    return "::" in s or any(c in "abcdefABCDEF" for c in s)


def btc_ok(s: str) -> bool:
    """Base58Check: decode and verify the 4-byte double-SHA256 checksum."""
    n = 0
    for ch in s:
        idx = _BASE58_ALPHABET.find(ch)
        if idx < 0:
            return False
        n = n * 58 + idx
    if n.bit_length() > 200:  # more than an address's 25 bytes
        return False
    raw = n.to_bytes(25, "big")
    payload, checksum = raw[:-4], raw[-4:]
    return hashlib.sha256(hashlib.sha256(payload).digest()).digest()[:4] == checksum


_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
# Korean domestic landline/mobile: leading 0, 9–11 digits (02-XXX-XXXX is 9).
_KR_DOMESTIC_PHONE_SHAPE = re.compile(r"^0\d{1,2}[ \t\-]\d{3,4}[ \t\-]\d{4}$")


def phone_digit_count_ok(s: str) -> bool:
    """Domestic phone: 10 digits (US area-code + number), or 11 with a leading
    1. Bare 7-digit runs are ZIP codes / section numbers, and 13+ digit hyphen
    runs are account/ID numbers — both are left to their own rules, which is
    why the old 7-15 range over-fired (PHONE outranks ID/ADDRESS on merge, so a
    loose range leaked ZIP and account digits in as phone FPs). `+CC` numbers
    are handled by intl_phone_ok / the identifiers.phone-intl rule. ISO-date
    shapes belong to the date rule (PHONE outranks DATE on equal-length
    merges, so reject here). Korean `0N-…` shapes are accepted at 9–11 digits
    so EN-only docs still catch landlines without Hangul/`KoreanDetector`."""
    if _ISO_DATE.fullmatch(s.strip()):
        return False
    # 3+ dots is an IPv4 shape (the phone charset includes "." for dotted
    # phones like 203.555.0136, which have at most 2) — leave to the ip rule.
    if s.count(".") >= 3:
        return False
    # "2012-214 14.2" holds ten digits and a dotted section after a hyphenated
    # number. That is a case cite, not a telephone.
    if re.search(r"\d-\d+\s+\d+\.\d+", s):
        return False
    d = _digits(s)
    surface = s.strip()
    # "(044-200-4965)- 1" is a phone closed by a paren and then a page number.
    # Folding deletes the page break, so the hyphen is what remains.
    if re.search(r"\)\s*-", surface):
        return False
    if (
        _KR_DOMESTIC_PHONE_SHAPE.fullmatch(surface)
        and d.startswith("0")
        and 9 <= len(d) <= 11
    ):
        return True
    if not (10 <= len(d) <= 11):
        return False
    # Korean bank-account hyphen shapes (non-0) are not phones.
    if (
        re.fullmatch(
            r"(?:\d{3}-\d{2}-\d{6}|\d{4}-\d{3}-\d{5,6}|\d{6}-\d{2}-\d{6})",
            surface,
        )
        and not d.startswith("0")
    ):
        return False
    # 11-digit noise that is neither NANP (+1…) nor Korean (0…) domestic.
    if len(d) == 11 and d[0] not in "01" and not surface.startswith("+"):
        return False
    # A 5-digit clump ("10332 1009 3") is a drawing dimension. Phone groups
    # are at most four digits, apart from a short country code already
    # accepted above.
    groups = re.findall(r"\d+", surface)
    if groups and max(len(group) for group in groups) > 4:
        return False
    return True


def intl_phone_ok(s: str) -> bool:
    """E.164 plausibility for +CC numbers: 8-15 digits."""
    return 8 <= len(_digits(s)) <= 15


def _ocr_digit_confusions(raw: str) -> str:
    """Map common OCR letter/digit confusions toward digits (idempotent)."""
    return raw.translate(str.maketrans("OoIlBS", "001158"))


def fuzzy_near_valid(raw: str, validator) -> bool:
    """True if a single OCR-style edit turns `raw` into a value `validator`
    accepts: common letter→digit confusions (O/0, I/l/1, B/8, S/5), one digit
    substituted, or two adjacent digits transposed. Used to recover checksummed
    IDs that OCR misread by one character — the common scanned-document failure
    mode. Length failures are not recoverable here (a substitution keeps the
    length), which is correct: a missing/extra digit is a different error class.
    Bounded to short runs."""
    if len(raw) > 40:
        return False
    candidates = [raw]
    confused = _ocr_digit_confusions(raw)
    if confused != raw:
        if validator(confused):
            return True
        candidates.append(confused)
    for candidate in candidates:
        for i, ch in enumerate(candidate):
            if not ch.isdigit():
                continue
            for d in "0123456789":
                if d == ch:
                    continue
                if validator(candidate[:i] + d + candidate[i + 1 :]):
                    return True
        for i in range(len(candidate) - 1):
            a, b = candidate[i], candidate[i + 1]
            if a.isdigit() and b.isdigit() and a != b:
                if validator(candidate[:i] + b + a + candidate[i + 2 :]):
                    return True
    return False
