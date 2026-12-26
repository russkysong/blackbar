"""Shared English entity metadata for labels and pseudonyms."""

from redactor.detection.entities import enrich_entities
from redactor.models import Category, Source, TextSpan


def _span(text: str, surface: str, category: Category) -> TextSpan:
    start = text.index(surface)
    return TextSpan(
        start=start,
        end=start + len(surface),
        text=surface,
        category=category,
        sources=[Source.REGEX],
    )


def _enriched(text: str, surface: str, category: Category) -> TextSpan:
    return enrich_entities(text, [_span(text, surface, category)])[0]


def test_enriches_english_person_roles_only_with_explicit_cues():
    attorney = _enriched(
        "Attorney: Margaret Ellison", "Margaret Ellison", Category.PERSON
    )
    executive = _enriched(
        "Chief Executive Officer Daniel Mercer", "Daniel Mercer", Category.PERSON
    )
    generic = _enriched("Met with Sarah Chen", "Sarah Chen", Category.PERSON)

    assert attorney.subtype == "attorney"
    assert executive.subtype == "executive"
    assert generic.subtype == "person"


def test_enriches_organization_subtypes_and_links_suffix_variant():
    full = _enriched("Baker & Cole LLP", "Baker & Cole LLP", Category.ORG)
    short = _enriched("Baker & Cole", "Baker & Cole", Category.ORG)
    company = _enriched("Meridian Robotics Inc.", "Meridian Robotics Inc.", Category.ORG)

    assert full.subtype == "law_firm"
    assert company.subtype == "company"
    assert full.entity_key == short.entity_key


def test_enriches_address_and_government_id_subtypes_from_labels():
    registered = _enriched(
        "Registered Office: 14 King Street, Bristol BS1 4QA",
        "14 King Street, Bristol BS1 4QA",
        Category.ADDRESS,
    )
    passport = _enriched(
        "Passport No. X8273645", "Passport No. X8273645", Category.GOV_ID
    )
    driver = _enriched(
        "Driver License: D123-4567-8901", "D123-4567-8901", Category.GOV_ID
    )

    assert registered.subtype == "registered_address"
    assert passport.subtype == "passport"
    assert driver.subtype == "driver_license"


def test_unrelated_categories_remain_backward_compatible():
    text = "Email: counsel@example.com"
    span = _enriched(text, "counsel@example.com", Category.EMAIL)

    assert span.subtype is None
    assert span.entity_key is None


def test_enriches_korean_entity_subtypes():
    attorney = _enriched("변호사 김민준", "김민준", Category.PERSON)
    law_firm = _enriched("법무법인 한빛", "법무법인 한빛", Category.ORG)
    company = _enriched("주식회사 새봄", "주식회사 새봄", Category.ORG)
    national_id = _enriched(
        "주민등록번호: 900101-1234567", "900101-1234567", Category.GOV_ID
    )

    assert attorney.subtype == "attorney"
    assert law_firm.subtype == "law_firm"
    assert company.subtype == "company"
    assert national_id.subtype == "national_id"


def test_korean_alias_labels_use_formal_category_names():
    from redactor.models import DocumentMeta, Proposal, ProposalStatus, RedactionBox
    from redactor.service import build_alias_map
    from redactor.session.store import DocumentState

    items = (
        ("김민준", Category.PERSON, "person", "person:kimminjun", "인물 1"),
        ("주식회사 새봄", Category.ORG, "company", "org:새봄", "회사 1"),
        ("한국연구원", Category.ORG, "organization", "org:한국연구원", "기관 1"),
        ("서울시 가상구", Category.ADDRESS, "address", None, "주소 1"),
        ("2026년 7월 14일", Category.DATE, None, None, "날짜 1"),
        ("1,500,000원", Category.AMOUNT, None, None, "금액 1"),
        ("900101-1234567", Category.GOV_ID, "national_id", None, "신분증번호 1"),
        ("010-1234-5678", Category.PHONE, None, None, "전화번호 1"),
        ("한국인@example.com", Category.EMAIL, None, None, "이메일 1"),
    )
    proposals = []
    offset = 0
    for index, (surface, category, subtype, entity_key, _expected) in enumerate(items):
        proposals.append(
            Proposal(
                id=f"k{index}",
                status=ProposalStatus.ACCEPTED,
                boxes=[RedactionBox(page=0, x0=0, y0=0, x1=100, y1=20)],
                span=TextSpan(
                    start=offset,
                    end=offset + len(surface),
                    text=surface,
                    category=category,
                    sources=[Source.STRUCTURE],
                    subtype=subtype,
                    entity_key=entity_key,
                ),
            )
        )
        offset += len(surface) + 1
    state = DocumentState(
        meta=DocumentMeta(
            id="abcdef123456", filename="korean.pdf", page_count=1,
            page_sizes=[(612, 792)], sha256="0" * 64,
        ),
        proposals=proposals,
    )

    aliases = build_alias_map(state)

    assert [aliases[surface] for surface, *_rest in items] == [
        expected for *_head, expected in items
    ]


def test_unique_surname_reference_links_to_full_person():
    text = "Attorney Margaret Ellison appeared. Ellison signed the filing."
    full = _span(text, "Margaret Ellison", Category.PERSON)
    surname_start = text.rindex("Ellison")
    surname = TextSpan(
        start=surname_start,
        end=surname_start + len("Ellison"),
        text="Ellison",
        category=Category.PERSON,
        sources=[Source.PROPAGATION],
    )

    enriched = enrich_entities(text, [full, surname])

    assert enriched[0].entity_key == enriched[1].entity_key


def test_ambiguous_shared_surname_is_not_linked_to_one_person():
    text = "Anna Smith met Robert Smith. Smith signed."
    spans = [
        _span(text, "Anna Smith", Category.PERSON),
        _span(text, "Robert Smith", Category.PERSON),
        TextSpan(
            start=text.rindex("Smith"),
            end=text.rindex("Smith") + len("Smith"),
            text="Smith",
            category=Category.PERSON,
            sources=[Source.PROPAGATION],
        ),
    ]

    enriched = enrich_entities(text, spans)

    assert enriched[2].entity_key == "person:smith"
    assert enriched[2].entity_key not in {
        enriched[0].entity_key,
        enriched[1].entity_key,
    }


def test_bilingual_paren_person_pairs_share_one_entity_key():
    text = (
        "담당 변호사 John Smith (김민준)이 검토했다.\n"
        "알렉산더 모건 (Alexander Morgan)은 외부 자문이다."
    )
    spans = [
        _span(text, "John Smith", Category.PERSON),
        _span(text, "김민준", Category.PERSON),
        _span(text, "알렉산더 모건", Category.PERSON),
        _span(text, "Alexander Morgan", Category.PERSON),
    ]

    enriched = enrich_entities(text, spans)
    by_text = {span.text: span.entity_key for span in enriched}

    assert by_text["John Smith"] == by_text["김민준"]
    assert by_text["Alexander Morgan"] == by_text["알렉산더 모건"]
    assert by_text["John Smith"] != by_text["Alexander Morgan"]
