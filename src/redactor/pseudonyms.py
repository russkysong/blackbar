"""Machine-wide pseudonym vault: stable realistic fakes per original surface.

The same original surface (per category) maps to the same fake value across
every document and session on this machine, forever:

- Assignments are persisted in a vault file (default
  ~/.config/blackbar/pseudonyms.json, settings-overridable) and a stored
  entry always wins — generation-logic changes or generator upgrades can never
  re-map an already-assigned surface.
- New assignments are generated deterministically: an HMAC of the vault's
  private secret over "category|normalized surface" seeds the generator, so
  even two machines sharing a vault file agree.
- Fakes must never be real-looking contactable values: phones land in the
  fictional 555-01xx range, SSNs in the SSA-reserved 987-65-43xx range,
  emails on @example.com, URLs on example.com; card fakes stay Luhn-valid so
  downstream validators accept the document shape.

The vault file contains original surfaces — it is as sensitive as the
documents themselves. It is written 0600 and must never be exported.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import string
from datetime import datetime, timezone
from pathlib import Path
from random import Random

from redactor.models import Category
from redactor.pseudonym_names import ValueGenerator

_VAULT_VERSION = 1

_MONTHS = [
    "January", "February", "March", "April", "May", "June", "July",
    "August", "September", "October", "November", "December",
]
_MONTH_RE = re.compile("|".join(_MONTHS))

# Curated common, short, memorable names replace a person's real ones, so the
# providers (which return obscure/hard-to-spell names). Sized 32x32 (1024 full
# combos) so the existing distinctness guarantees hold: the _token_fake salt
# loop can assign up to 32 distinct fakes per role (first/last) before it could
# fall back to an echo. Ceiling: >32 distinct first- or last-name tokens in one
# machine-wide vault lifetime — enlarge the list if a heavy user ever hits it.
_COMMON_FIRST = [
    "John", "Mary", "James", "Anna", "David", "Sarah", "Mark", "Lisa",
    "Paul", "Emma", "Jack", "Kate", "Luke", "Mia", "Ryan", "Eva",
    "Alex", "Amy", "Tom", "Beth", "Dan", "Jane", "Mike", "Lily",
    "Ben", "Zoe", "Sam", "Rose", "Max", "Ivy", "Leo", "Nora",
]
_COMMON_LAST = [
    "Smith", "Lee", "Brown", "Clark", "Hall", "Young", "King", "Bell",
    "Reed", "Ford", "Wells", "Day", "Hale", "Cole", "West", "Banks",
    "Stone", "Webb", "Frost", "Lane", "Quinn", "Price", "Burns", "Grant",
    "Cook", "Hart", "Page", "Ross", "Hill", "Fisher", "Hunter", "Mills",
]

_KOREAN_FAMILY = [
    "강", "고", "권", "김", "남", "노", "문", "박", "배", "서", "송", "신",
    "안", "오", "유", "윤", "이", "임", "장", "전", "정", "조", "최", "한",
]
_KOREAN_GIVEN = [
    "가람", "가온", "나래", "다온", "도윤", "라온", "민서", "민재", "보람", "서윤",
    "서준", "소율", "수민", "시우", "아라", "예린", "유나", "유진", "은호", "이안",
    "재윤", "지민", "지우", "지호", "채원", "하람", "하린", "하윤", "현서", "현우",
    "호준", "희원",
]
_KOREAN_ORG_STEMS = [
    "가람", "나래", "누리", "다온", "라온", "마루", "보람", "새길", "온빛", "한결",
]


def _normalize(surface: str) -> str:
    """Collapse whitespace (line wraps) and casefold for stable keying."""
    return " ".join(surface.split()).casefold()


def _embeds(fake: str, original: str) -> bool:
    """Whole words, or any substring for numbers: "2026.10.03" re-shows "2026.1"."""
    return _contains_words(fake, original) or (
        any(ch.isdigit() for ch in original) and original in fake)


def _contains_words(haystack: str, needle: str) -> bool:
    """True when needle appears in haystack as whole words."""
    return bool(needle) and re.search(rf"(?<!\w){re.escape(needle)}(?!\w)", haystack) is not None


class PseudonymVault:
    """Persistent original→fake assignments with deterministic generation."""

    def __init__(self, path: Path):
        self._protected: set[str] = set()
        self.path = path
        self._data: dict = {}
        self._fakes_norm: set[str] = set()
        self._load()

    # --- persistence -------------------------------------------------------

    def _load(self) -> None:
        if self.path.exists():
            self._data = json.loads(self.path.read_text())
        else:
            self._data = {
                "version": _VAULT_VERSION,
                "secret": secrets.token_hex(32),
                "entries": {},
            }
            self._save()
        # person_tokens: "<role>|<normalized token>" -> fake token, so a full
        # name and its surname-only references compose the same fake family.
        # Tolerate vaults written before this namespace existed.
        self._data.setdefault("person_tokens", {})
        self._fakes_norm = {
            _normalize(e["fake"]) for e in self._data["entries"].values()
        }

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        os.chmod(self.path.parent, 0o700)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._data, indent=2) + "\n")
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.path)

    # --- public API --------------------------------------------------------

    def get_or_create(
        self,
        surface: str,
        category: Category | str,
        *,
        subtype: str | None = None,
        entity_key: str | None = None,
    ) -> str:
        cat = category.value if isinstance(category, Category) else str(category)
        key = f"{cat}|{_normalize(surface)}"
        entry = self._data["entries"].get(key)
        if entry is not None:
            # Stored assignments always win. Attach new metadata lazily so an
            # old vault entry can become the anchor for newly discovered aliases.
            if entity_key and not entry.get("entity_key"):
                entry["entity_key"] = entity_key
                entry["subtype"] = subtype
                self._save()
            return entry["fake"]

        if entity_key:
            family = next(
                (
                    existing
                    for existing in self._data["entries"].values()
                    if existing.get("category") == cat
                    and existing.get("entity_key") == entity_key
                ),
                None,
            )
            if family is not None and (cat != "person" or bool(re.search(r"[가-힣]", surface))
                                       != bool(re.search(r"[가-힣]", family["surface"]))):
                fake = family["fake"]
                if cat == "person" and len(surface.split()) == 1 and any(
                    e.get("entity_key") == entity_key and e.get("category") == cat
                    and _normalize(e["surface"]).endswith(" " + _normalize(surface))
                    for e in self._data["entries"].values()
                ):
                    fake = fake[0] if re.fullmatch(r"[가-힣]{2,4}", fake) else fake.split()[-1]
                self._data["entries"][key] = {
                    "surface": surface,
                    "category": cat,
                    "subtype": subtype,
                    "entity_key": entity_key,
                    "fake": fake,
                    "created_at": datetime.now(timezone.utc).isoformat(),
                }
                self._save()
                return fake

        # Person fakes compose from per-token fakes (full name and surname
        # share a family); other categories use whole-surface generation.
        if cat == "person":
            spaced = re.fullmatch(r"[가-힣](?:[ \t][가-힣]){1,3}", surface.strip())
            if spaced:
                # A signature block's "김 민 준" is 김민준: same fake, spaced the
                # same way ("안 지 우"), never an English per-token name.
                joined = self.get_or_create(
                    re.sub(r"\s", "", surface), cat, subtype=subtype, entity_key=entity_key
                )
                fake = " ".join(joined) if re.fullmatch(r"[가-힣]{2,4}", joined) else joined
            elif re.fullmatch(r"[가-힣]{2,4}", surface.strip()):
                fake = self._korean_person_fake(surface)
            else:
                fake = self._person_fake(surface)
            self._data["entries"][key] = {
                "surface": surface,
                "category": cat,
                "subtype": subtype,
                "entity_key": entity_key,
                "fake": fake,
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
            self._fakes_norm.add(_normalize(fake))
            self._save()
            return fake

        secret = bytes.fromhex(self._data["secret"])
        for salt in range(64):
            seed_key = (
                f"{cat}|entity|{entity_key}|{subtype or ''}"
                if entity_key
                else key
            )
            seed = int.from_bytes(
                hmac.new(
                    secret, f"{seed_key}|{salt}".encode(), hashlib.sha256
                ).digest()[:8],
                "big",
            )
            fake = _generate(surface, cat, seed, subtype=subtype)
            # Korean organization stems are finite; retain stored fakes and disambiguate new ones.
            if salt >= 32 and cat == "org" and re.search(r"[가-힣]", surface):
                fake += f" {seed % 1_000_000:06d}"
            norm = _normalize(fake)
            # A fake must not collide with another fake, echo any known
            # original, or carry its own original inside it (an address fake
            # for "New York" that lands on the state "New York").
            if (
                norm not in self._fakes_norm
                and not _contains_words(norm, _normalize(surface))
                # Nor any other original in the document being exported: a fake
                # date "2026년 07월 09일" next to a real "2026년 07월" would put
                # that original back on the page.
                and not any(_embeds(norm, other) for other in self._protected
                            # "주식회사" inside "주식회사 퀀텀포트" may stay in its fake.
                            if not _contains_words(_normalize(surface), other))
                and not any(
                    norm == _normalize(e["surface"])
                    for e in self._data["entries"].values()
                )
            ):
                break
        else:  # pragma: no cover - refuse if every collision-checked candidate is occupied
            raise RuntimeError(f"could not generate unique pseudonym for {surface!r}")

        self._data["entries"][key] = {
            "surface": surface,
            "category": cat,
            "subtype": subtype,
            "entity_key": entity_key,
            "fake": fake,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        self._fakes_norm.add(norm)
        self._save()
        return fake

    def _korean_person_fake(self, surface: str) -> str:
        """Stable Korean family-name + two-syllable given-name replacement."""
        secret = bytes.fromhex(self._data["secret"])
        existing = set(self._fakes_norm)
        for salt in range(64):
            digest = hmac.new(
                secret,
                f"korean_person|{_normalize(surface)}|{salt}".encode(),
                hashlib.sha256,
            ).digest()
            fake = _KOREAN_FAMILY[digest[0] % len(_KOREAN_FAMILY)] + _KOREAN_GIVEN[
                digest[1] % len(_KOREAN_GIVEN)
            ]
            if _normalize(fake) not in existing and _normalize(fake) != _normalize(surface):
                return fake
        raise RuntimeError("could not generate unique Korean person pseudonym")

    def _person_fake(self, surface: str) -> str:
        """Compose a person fake from per-token fakes so any sub-form (full
        name, surname only) stays consistent. The last (or only) token is a
        surname; earlier tokens are first/middle names."""
        tokens = _normalize(surface).split()
        if not tokens:
            return surface
        n = len(tokens)
        parts = [
            self._token_fake(tok, is_surname=(i == n - 1))
            for i, tok in enumerate(tokens)
        ]
        return " ".join(parts)

    def _token_fake(self, token: str, is_surname: bool) -> str:
        """Stable fake for one name token, by role. Persisted so the same
        token composes identically wherever it appears."""
        role = "last" if is_surname else "first"
        tok_key = f"{role}|{token}"
        tokmap = self._data["person_tokens"]
        if tok_key in tokmap:
            return tokmap[tok_key]

        secret = bytes.fromhex(self._data["secret"])
        existing = {v for k, v in tokmap.items() if k.startswith(f"{role}|")}
        fake = token  # fallback (only if the 32-name pool is exhausted — see above)
        pool = _COMMON_LAST if is_surname else _COMMON_FIRST
        for salt in range(64):
            seed = int.from_bytes(
                hmac.new(
                    secret, f"person_token|{tok_key}|{salt}".encode(), hashlib.sha256
                ).digest()[:8],
                "big",
            )
            fake = pool[seed % len(pool)]
            if fake not in existing and _normalize(fake) != _normalize(token):
                break
        tokmap[tok_key] = fake
        return fake

    def protect(self, surfaces) -> None:
        """Originals a new fake must not contain (the document's accepted values)."""
        self._protected = {_normalize(x) for x in surfaces if x and len(_normalize(x)) >= 4}

    def __len__(self) -> int:
        return len(self._data["entries"])


# --- deterministic generation per category ---------------------------------


_ENGLISH_ORG_SUFFIX_RE = re.compile(
    r"(?:,?\s+(?:Co\.,?\s+Ltd\.?|Corp(?:oration)?\.?|Inc\.?|Incorporated|LLC|L\.L\.C\.|"
    r"Ltd\.?|Limited|LLP|LP|PLC|GmbH|AG|S\.A\.|N\.V\.|B\.V\.|Holdings|Group|Partners))$"
)


def _generate(
    surface: str, category: str, seed: int, *, subtype: str | None = None
) -> str:
    rng = Random(seed)
    faker = ValueGenerator(seed)
    faker.seed_instance(seed)
    # category == "person" is handled by PseudonymVault._person_fake (per-token
    # composition) and never reaches here.
    if category == "org":
        if any("가" <= ch <= "힣" for ch in surface):
            stem = _KOREAN_ORG_STEMS[rng.randrange(len(_KOREAN_ORG_STEMS))]
            if subtype == "law_firm" or re.match(r"법무법인", surface):
                limited = "(유한) " if "(유한)" in surface.replace(" ", "") else ""
                return f"법무법인 {limited}{stem}".replace("  ", " ")
            company = re.match(r"(주식회사|유한회사|합자회사|합명회사)", surface)
            if subtype == "company" or company:
                return f"{company.group(1) if company else '주식회사'} {stem}"
            suffix = next(
                (s for s in ("은행", "병원", "연구원", "대학교", "협회", "재단", "기관") if surface.endswith(s)),
                "기관",
            )
            return f"{stem}{suffix}"
        if subtype == "law_firm":
            return f"{faker.last_name()} & {faker.last_name()} LLP"
        # An acronym gets an acronym ("RFI" -> "QDT"): a full company name
        # wrapped into a three-letter box no longer reads back as one string.
        if re.fullmatch(r"[A-Z]{2,6}", surface.strip()):
            letters = string.ascii_uppercase
            return "".join(rng.choice(letters) for _ in surface.strip())
        # Keep the stand-in about as long as the original: replace mode draws
        # it inside the original's box, and "Acme Corp" cannot hold
        # "Martinez, Schwartz and Campbell". A legal suffix carries over.
        suffix = _ENGLISH_ORG_SUFFIX_RE.search(surface)
        if suffix:
            return f"{faker.last_name()}{suffix.group(0)}"
        candidates = [faker.company() for _ in range(4)]
        return min(candidates, key=len)
    if category == "email":
        slug = faker.last_name().lower() + "." + faker.first_name().lower()
        return f"{slug}@example.com"
    if category == "phone":
        return _fake_phone(surface, rng)
    if category == "address":
        if any("가" <= ch <= "힣" for ch in surface):
            return f"가상특별시 가상구 가상로 {rng.randrange(1, 200)}"
        # As many comma-separated parts as the original, so the stand-in fits
        # its box: "123 Main St" gets a street, not a street, city and ZIP.
        parts = [f"{faker.building_number()} {faker.street_name()}", faker.city(), f"{faker.state()} {faker.zipcode()}"]
        return ", ".join(parts[: max(1, min(3, surface.count(",") + 1))])
    if category == "ssn":
        return _reflow_digits(surface, "9876543" + f"{rng.randrange(100):02d}"[:2])
    if category == "credit_card":
        return _fake_card(surface, rng)
    if category == "date":
        return _fake_date(surface, rng)
    if category == "date_operative":
        # Operative dates still get a fake if the user chooses to redact one in
        # review; same shape as a personal date.
        return _fake_date(surface, rng)
    if category == "jurisdiction":
        # Jurisdiction is review-only by default; a reviewer who explicitly
        # redacts a governing-law place gets a fake country, not the real one.
        return faker.country()
    if category == "gov_id" and re.fullmatch(r"\d{6}\s*-\s*[1-8]\d{6}", surface):
        return _fake_korean_resident_id(surface, rng)
    if category == "gov_id" and (
        re.fullmatch(r"\d{3}-\d{2}-\d{5}", surface)
        or (subtype == "business_reg" and re.fullmatch(r"\d{10}", surface))
    ):
        return _fake_korean_business_reg(surface, rng)
    if category == "url":
        scheme = "https://" if surface.lower().startswith("https") else (
            "http://" if surface.lower().startswith("http:") else "www."
        )
        token = "".join(rng.choices(string.ascii_lowercase + string.digits, k=6))
        return f"{scheme}example.com/{token}"
    if category == "ip":
        if "." in surface and ":" not in surface.split(".")[0]:
            return ".".join(str(rng.randrange(1, 255)) for _ in range(4))
        return "2001:db8:" + ":".join(f"{rng.randrange(16**4):x}" for _ in range(4))
    # id, gov_id, crypto, bank, amount, other: format-preserving substitution.
    fake = _substitute_classes(surface, rng)
    if _normalize(fake) == _normalize(surface):
        # Nothing to mutate: _substitute_classes only touches digit-bearing
        # tokens, so an all-letters surface (e.g. an OTHER surface from
        # search-redact, like "Vossberg Holdings LLC") echoed the original.
        # Fall back to a deterministic generic fake that keeps the word/casing
        # shape without leaking the original's letters; the caller's salt loop
        # still guards collisions and echoes.
        fake = _generic_alpha_fake(surface, faker)
    return fake


def _generic_alpha_fake(surface: str, faker: ValueGenerator) -> str:
    """Deterministic distinct fake for a surface with no digit-bearing token:
    one seeded faker word per original token, matching each token's
    capitalization, so the result preserves the original's shape (word count,
    caps) without echoing any of its letters. `faker` is already seeded by the
    caller, so the output stays HMAC-deterministic."""
    parts = []
    for token in surface.split():
        word = faker.word()
        if token.isupper():
            word = word.upper()
        elif token[:1].isupper():
            word = word.capitalize()
        parts.append(word)
    return " ".join(parts) or faker.word()


def _fake_phone(surface: str, rng: Random) -> str:
    """Format-preserving: keep the original punctuation, replace the digits;
    the last 7 digits always form the fictional 555-01xx block."""
    n = sum(c.isdigit() for c in surface)
    digits = [str(rng.randrange(10)) for _ in range(n)]
    if n >= 7:
        digits[-7:] = list("55501" + f"{rng.randrange(100):02d}")
    return _reflow_digits(surface, "".join(digits))


def _fake_korean_resident_id(surface: str, rng: Random) -> str:
    from redactor.detection.checksums import korean_resident_id_ok

    digits = [str(rng.randrange(10)) for _ in range(13)]
    digits[6] = str(rng.randrange(1, 9))
    candidate = _reflow_digits(surface, "".join(digits))
    # Guarantee an invalid checksum without leaking any original digit.
    if korean_resident_id_ok(candidate):
        digits[-1] = str((int(digits[-1]) + 1) % 10)
        candidate = _reflow_digits(surface, "".join(digits))
    return candidate


def _fake_korean_business_reg(surface: str, rng: Random) -> str:
    """Format-preserving BRN fake with a valid NTS checksum."""
    from redactor.detection.checksums import korean_business_reg_ok

    weights = (1, 3, 7, 1, 3, 7, 1, 3, 5)
    for _ in range(32):
        nine = [str(rng.randrange(10)) for _ in range(9)]
        total = sum(int(ch) * w for ch, w in zip(nine, weights))
        total += (int(nine[8]) * 5) // 10
        check = (10 - total % 10) % 10
        digits = "".join(nine) + str(check)
        if digits == "0000000000":
            continue
        candidate = _reflow_digits(surface, digits)
        if (
            korean_business_reg_ok(candidate)
            and candidate.replace("-", "") != "".join(c for c in surface if c.isdigit())
        ):
            return candidate
    return _reflow_digits(surface, "1108112345")


def _fake_card(surface: str, rng: Random) -> str:
    """Digit-class substitution keeping the first (network) digit, with the
    final digit fixed so the fake stays Luhn-valid."""
    n = sum(c.isdigit() for c in surface)
    digits = [surface.strip()[0] if surface.strip()[0].isdigit() else "4"]
    digits += [str(rng.randrange(10)) for _ in range(n - 1)]
    total = 0
    for i, ch in enumerate(reversed(digits[:-1]), start=1):
        d = int(ch)
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    digits[-1] = str((10 - total % 10) % 10)
    return _reflow_digits(surface, "".join(digits))


def _fake_date(surface: str, rng: Random) -> str:
    """Swap month names deterministically; 4-digit runs become 202x years,
    1-2 digit runs clamp to 1-28; separators and word layout are preserved."""
    out = _MONTH_RE.sub(lambda m: _MONTHS[rng.randrange(12)], surface)

    def sub_run(m: re.Match) -> str:
        run = m.group(0)
        if len(run) == 4:
            return f"202{rng.randrange(10)}"
        # 1-12 is a valid month and a valid day, so "04.12" never becomes "25.14".
        if len(run) <= 2:
            return str(rng.randrange(1, 13)).zfill(len(run))
        # Compact birth dates ("630207", "19630207") used to come back unchanged:
        # the "fake" was the original.
        month, day = rng.randrange(1, 13), rng.randrange(1, 13)
        if len(run) == 6:
            return f"{rng.randrange(100):02d}{month:02d}{day:02d}"
        if len(run) == 8:
            return f"202{rng.randrange(10)}{month:02d}{day:02d}"
        return "".join(str(rng.randrange(10)) for _ in run)

    return re.sub(r"\d+", sub_run, out)


def _reflow_digits(template: str, digits: str) -> str:
    """Pour `digits` into `template`'s digit positions, keeping every
    non-digit character (separators, +, parens) exactly where it was."""
    it = iter(digits)
    return "".join(next(it, "0") if c.isdigit() else c for c in template)


def _substitute_classes(surface: str, rng: Random) -> str:
    """Replace alphanumerics inside code-like tokens (tokens containing a
    digit), preserving character classes; label words (\"Passport\", \"No.\")
    pass through untouched."""

    def sub_token(token: str) -> str:
        if not any(c.isdigit() for c in token):
            return token
        out = []
        for c in token:
            if c.isdigit():
                out.append(str(rng.randrange(10)))
            elif c.isalpha():
                pool = string.ascii_uppercase if c.isupper() else string.ascii_lowercase
                out.append(rng.choice(pool))
            else:
                out.append(c)
        return "".join(out)

    return " ".join(sub_token(t) for t in surface.split())
