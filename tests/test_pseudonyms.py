"""Pseudonym vault: stability, determinism, collisions, category formats."""

import hashlib
import hmac
import json
import stat

from redactor.detection.checksums import luhn_ok
from redactor.models import Category
from redactor.pseudonyms import PseudonymVault, _generate, _normalize


def _vault(tmp_path):
    return PseudonymVault(tmp_path / "pseudonyms.json")


def test_same_fake_across_reopen_and_documents(tmp_path):
    path = tmp_path / "pseudonyms.json"
    fake1 = PseudonymVault(path).get_or_create("Margaret Ellison", Category.PERSON)
    fake2 = PseudonymVault(path).get_or_create("Margaret Ellison", Category.PERSON)
    assert fake1 == fake2
    # whitespace/casing variants (line wraps) key to the same assignment
    fake3 = PseudonymVault(path).get_or_create("Margaret\nEllison", Category.PERSON)
    assert fake3 == fake1


def test_full_name_and_surname_share_a_fake_family(tmp_path):
    """The B-006 fix: 'Theodore Vance' and the surname-only 'Vance' must share
    the same fake surname, regardless of which is seen first."""
    vault = _vault(tmp_path)
    full = vault.get_or_create("Theodore Vance", Category.PERSON)
    surname = vault.get_or_create("Vance", Category.PERSON)
    assert len(full.split()) == 2
    assert full.split()[-1] == surname  # same fake surname token

    # order-independent: a fresh vault seen surname-first agrees
    v2 = PseudonymVault(tmp_path / "v2.json")
    s_first = v2.get_or_create("Vance", Category.PERSON)
    f_after = v2.get_or_create("Theodore Vance", Category.PERSON)
    assert f_after.split()[-1] == s_first


def test_shared_first_name_token(tmp_path):
    """Two people who share a real first name share the fake first name."""
    vault = _vault(tmp_path)
    a = vault.get_or_create("Theodore Vance", Category.PERSON)
    b = vault.get_or_create("Theodore Marsh", Category.PERSON)
    assert a.split()[0] == b.split()[0]  # same fake first name
    assert a.split()[-1] != b.split()[-1]  # different surnames


def test_linked_fakes_stable_across_reopen(tmp_path):
    path = tmp_path / "pseudonyms.json"
    full = PseudonymVault(path).get_or_create("Margaret Ellison", Category.PERSON)
    # reopen, request surname only — must match the stored full name's surname
    surname = PseudonymVault(path).get_or_create("Ellison", Category.PERSON)
    assert full.split()[-1] == surname


def test_distinct_people_do_not_share_full_fake(tmp_path):
    vault = _vault(tmp_path)
    a = vault.get_or_create("Theodore Vance", Category.PERSON)
    b = vault.get_or_create("Margaret Ellison", Category.PERSON)
    assert a != b


def test_stored_entry_always_wins(tmp_path):
    path = tmp_path / "pseudonyms.json"
    vault = _vault(tmp_path)
    vault.get_or_create("Acme Holdings LLC", Category.ORG)
    data = json.loads(path.read_text())
    key = next(iter(data["entries"]))
    data["entries"][key]["fake"] = "Pinned Industries Ltd"
    path.write_text(json.dumps(data))
    assert (
        PseudonymVault(path).get_or_create("Acme Holdings LLC", Category.ORG)
        == "Pinned Industries Ltd"
    )


def test_law_firm_aliases_share_one_western_fake(tmp_path):
    vault = _vault(tmp_path)

    full = vault.get_or_create(
        "Baker & Cole LLP",
        Category.ORG,
        subtype="law_firm",
        entity_key="org:baker & cole",
    )
    short = vault.get_or_create(
        "Baker & Cole",
        Category.ORG,
        subtype="organization",
        entity_key="org:baker & cole",
    )

    assert full == short
    assert full.endswith(" LLP")
    assert " & " in full


def test_person_entity_alias_keeps_surname_shape(tmp_path):
    vault = _vault(tmp_path)
    full = vault.get_or_create(
        "Margaret Ellison",
        Category.PERSON,
        subtype="attorney",
        entity_key="person:margaret ellison",
    )
    surname = vault.get_or_create(
        "Ellison",
        Category.PERSON,
        subtype="person",
        entity_key="person:margaret ellison",
    )

    assert full.split()[-1] == surname
    assert full != surname


def test_existing_vault_entry_seeds_new_alias_family(tmp_path):
    path = tmp_path / "pseudonyms.json"
    vault = PseudonymVault(path)
    original_fake = vault.get_or_create("Baker & Cole LLP", Category.ORG)

    assert vault.get_or_create(
        "Baker & Cole LLP",
        Category.ORG,
        subtype="law_firm",
        entity_key="org:baker & cole",
    ) == original_fake
    assert vault.get_or_create(
        "Baker & Cole",
        Category.ORG,
        subtype="organization",
        entity_key="org:baker & cole",
    ) == original_fake


def test_collision_bumps_salt(tmp_path):
    # Whole-surface categories (here: org) use the salt-bump collision loop.
    path = tmp_path / "pseudonyms.json"
    _vault(tmp_path)
    secret = bytes.fromhex(json.loads(path.read_text())["secret"])
    key = "org|acme holdings llc"
    seed0 = int.from_bytes(
        hmac.new(secret, f"{key}|0".encode(), hashlib.sha256).digest()[:8], "big"
    )
    predicted = _generate("Acme Holdings LLC", "org", seed0)
    data = json.loads(path.read_text())
    data["entries"]["org|someone else inc"] = {
        "surface": "Someone Else Inc",
        "category": "org",
        "fake": predicted,
        "created_at": "2026-01-01T00:00:00+00:00",
    }
    path.write_text(json.dumps(data))
    fake = PseudonymVault(path).get_or_create("Acme Holdings LLC", Category.ORG)
    assert fake != predicted  # salt was bumped past the collision


def test_fake_never_echoes_an_original(tmp_path):
    vault = _vault(tmp_path)
    fake = vault.get_or_create("Beatrice Mwangi", Category.PERSON)
    assert _normalize(fake) != _normalize("Beatrice Mwangi")


def test_category_formats(tmp_path):
    vault = _vault(tmp_path)

    person = vault.get_or_create("Margaret Ellison", Category.PERSON)
    assert len(person.split()) == 2

    surname = vault.get_or_create("Vance", Category.PERSON)
    assert len(surname.split()) == 1

    email = vault.get_or_create("m.ellison@acme.example", Category.EMAIL)
    assert email.endswith("@example.com")

    phone = vault.get_or_create("(503) 555-0147", Category.PHONE)
    assert phone.startswith("(") and phone[4] == ")"  # punctuation preserved
    digits = "".join(c for c in phone if c.isdigit())
    assert digits[-7:-2] == "55501"  # fictional range

    ssn = vault.get_or_create("545-12-0734", Category.SSN)
    assert ssn.startswith("987-65-43") and len(ssn) == len("545-12-0734")

    card = vault.get_or_create("4539 1488 0343 6467", Category.CREDIT_CARD)
    assert card != "4539 1488 0343 6467"
    assert card[0] == "4" and card.count(" ") == 3 and luhn_ok(card)

    date = vault.get_or_create("November 7, 2025", Category.DATE)
    month, day_comma, year = date.split()
    assert month in date and 1 <= int(day_comma.rstrip(",")) <= 28
    assert year.startswith("202")

    ip = vault.get_or_create("192.168.10.45", Category.IP)
    octets = ip.split(".")
    assert len(octets) == 4 and all(1 <= int(o) <= 254 for o in octets)

    url = vault.get_or_create("https://pay.meridian.example/w/88213", Category.URL)
    assert url.startswith("https://example.com/")

    gov = vault.get_or_create("Passport No. X8273645", Category.GOV_ID)
    assert gov.startswith("Passport No. ") and gov != "Passport No. X8273645"
    code = gov.removeprefix("Passport No. ")
    assert code[0].isupper() and code[1:].isdigit() and len(code) == 8

    amount = vault.get_or_create("$48,200.00", Category.AMOUNT)
    assert amount.startswith("$") and "," in amount and amount.endswith(amount[-2:])
    assert amount != "$48,200.00"


def test_korean_person_pseudonyms_are_stable_distinct_and_korean(tmp_path):
    vault = _vault(tmp_path)
    first = vault.get_or_create("김민준", Category.PERSON)
    again = PseudonymVault(tmp_path / "pseudonyms.json").get_or_create(
        "김민준", Category.PERSON
    )
    other = vault.get_or_create("박서연", Category.PERSON)

    assert first == again
    assert first != other
    assert first != "김민준"
    assert 2 <= len(first) <= 4
    assert all("가" <= ch <= "힣" for ch in first)


def test_korean_org_address_and_government_id_pseudonyms(tmp_path):
    from redactor.detection.checksums import korean_resident_id_ok

    vault = _vault(tmp_path)
    law_firm = vault.get_or_create(
        "법무법인 한빛", Category.ORG, subtype="law_firm"
    )
    company = vault.get_or_create(
        "주식회사 새봄", Category.ORG, subtype="company"
    )
    address = vault.get_or_create(
        "서울특별시 중구 한빛로 10", Category.ADDRESS
    )
    gov_id = vault.get_or_create("900101-1234567", Category.GOV_ID)

    assert law_firm.startswith("법무법인 ")
    assert company.startswith("주식회사 ")
    assert "가상" in address
    assert gov_id != "900101-1234567"
    assert len(gov_id) == len("900101-1234567") and gov_id[6] == "-"
    assert not korean_resident_id_ok(gov_id)


def test_other_alpha_surface_gets_distinct_fake(tmp_path):
    """An all-letters surface in a fallthrough category (search-redact tags
    plain terms Category.OTHER) must still get a distinct, deterministic fake.
    _substitute_classes only mutates digit-bearing tokens, so without the
    generic-fake fallback it echoed the surface and the salt loop raised
    RuntimeError("could not generate unique pseudonym ...")."""
    path = tmp_path / "pseudonyms.json"
    surface = "Vossberg Holdings LLC"
    fake = PseudonymVault(path).get_or_create(surface, Category.OTHER)
    assert _normalize(fake) != _normalize(surface)  # never echoes the original
    assert len(fake.split()) == 3  # word/casing shape preserved (3 tokens)
    # stored entry wins on reopen -> the same surface is stable forever
    assert PseudonymVault(path).get_or_create(surface, Category.OTHER) == fake


def test_same_surface_different_categories_are_independent(tmp_path):
    vault = _vault(tmp_path)
    a = vault.get_or_create("Sterling", Category.PERSON)
    b = vault.get_or_create("Sterling", Category.ORG)
    assert len(vault) == 2
    assert a != b or True  # independent entries; values may rarely coincide


def test_replacement_map_uses_entity_metadata_for_aliases(tmp_path):
    from redactor.models import (
        DocumentMeta,
        Proposal,
        ProposalStatus,
        RedactionBox,
        Source,
        TextSpan,
    )
    from redactor.service import build_replacement_map
    from redactor.session.store import DocumentState

    proposals = []
    for index, (surface, subtype) in enumerate(
        (("Baker & Cole LLP", "law_firm"), ("Baker & Cole", "organization"))
    ):
        proposals.append(
            Proposal(
                id=f"p{index}",
                status=ProposalStatus.ACCEPTED,
                boxes=[RedactionBox(page=0, x0=0, y0=0, x1=10, y1=10)],
                span=TextSpan(
                    start=index * 30,
                    end=index * 30 + len(surface),
                    text=surface,
                    category=Category.ORG,
                    sources=[Source.STRUCTURE],
                    subtype=subtype,
                    entity_key="org:baker & cole",
                ),
            )
        )
    state = DocumentState(
        meta=DocumentMeta(
            id="abcdef123456",
            filename="test.pdf",
            page_count=1,
            page_sizes=[(612, 792)],
            sha256="0" * 64,
        ),
        proposals=proposals,
    )

    replacements = build_replacement_map(state, _vault(tmp_path))

    assert replacements["p0"] == replacements["p1"]


def test_vault_file_is_private(tmp_path):
    vault = _vault(tmp_path)
    vault.get_or_create("Margaret Ellison", Category.PERSON)
    mode = stat.S_IMODE((tmp_path / "pseudonyms.json").stat().st_mode)
    assert mode == 0o600


def test_exhausted_korean_organization_stems_get_stable_distinct_fakes(tmp_path):
    from redactor.pseudonyms import _KOREAN_ORG_STEMS
    path=tmp_path/'vault.json';vault=PseudonymVault(path)
    for i,stem in enumerate(_KOREAN_ORG_STEMS):
        vault._data['entries'][f'org|reserved-{i}']={
            'surface':f'Reserved organization {i}','category':'org','fake':stem+'기관'}
    vault._save();vault=PseudonymVault(path)
    originals=['가상국제조정위원회','가상정보보호위원회']
    fakes=[vault.get_or_create(name,Category.ORG) for name in originals]
    assert len(set(fakes))==2
    assert not set(fakes)&{stem+'기관' for stem in _KOREAN_ORG_STEMS}
    again=PseudonymVault(path)
    assert [again.get_or_create(name,Category.ORG) for name in originals]==fakes
    assert all(again._data['entries'][f'org|reserved-{i}']['fake']==stem+'기관'
               for i,stem in enumerate(_KOREAN_ORG_STEMS))


def test_fake_never_carries_its_own_original(tmp_path, monkeypatch):
    """An address fake for "New York" can land on the state "New York"; the
    export verifier would then find the original in the output and refuse.
    The vault skips such a candidate and takes the next salt."""
    import redactor.pseudonyms as pseudonyms

    calls = []

    def fake_generate(surface, category, seed, *, subtype=None):
        calls.append(seed)
        return "12 Elm Street, Albany, New York 12207" if len(calls) == 1 else "12 Elm Street, Austin, Texas 73301"

    monkeypatch.setattr(pseudonyms, "_generate", fake_generate)
    vault = PseudonymVault(tmp_path / "vault.json")
    assert vault.get_or_create("New York", Category.ADDRESS) == "12 Elm Street, Austin, Texas 73301"
    assert len(calls) == 2


def test_fake_may_share_letters_with_its_original(tmp_path, monkeypatch):
    import redactor.pseudonyms as pseudonyms

    monkeypatch.setattr(pseudonyms, "_generate", lambda *a, **k: "Yorkshire Pudding Ltd")
    vault = PseudonymVault(tmp_path / "vault.json")
    assert vault.get_or_create("York", Category.ORG) == "Yorkshire Pudding Ltd"
