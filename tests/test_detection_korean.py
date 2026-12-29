"""Korean deterministic detection over OCR/plain canonical text."""

import re

from redactor.models import Category


def _texts(spans, category):
    return [span.text for span in spans if span.category is category]


def test_korean_contract_parties_dates_amount_and_resident_id():
    from redactor.detection.korean import KoreanDetector

    text = (
        "용역계약서\n"
        "법무법인(유한) 한빛(이하 '법인')과 김민준(이하 '인턴')은 계약한다.\n"
        "한빛은 김민준에게 용역을 요청한다.\n"
        "계약기간은 2026년 2월 23일부터 2026년 3월 22일까지다.\n"
        "보수는 세전 1,500,000원을 지급한다.\n"
        "주민등록번호: 900101-1234567"
    )
    spans = KoreanDetector().detect(text)

    persons = _texts(spans, Category.PERSON)
    orgs = _texts(spans, Category.ORG)
    assert "김민준" in persons
    assert "법무법인(유한) 한빛" in orgs
    assert orgs.count("한빛") == 2
    assert _texts(spans, Category.DATE) == []
    assert _texts(spans, Category.DATE_OPERATIVE) == [
        "2026년 2월 23일",
        "2026년 3월 22일",
    ]
    assert _texts(spans, Category.AMOUNT) == ["1,500,000원"]
    assert _texts(spans, Category.GOV_ID) == ["900101-1234567"]
    assert all(text[s.start : s.end] == s.text for s in spans)


def test_korean_labeled_government_ids():
    from redactor.detection.korean import KoreanDetector

    text = (
        "외국인등록번호 900101-5234567\n"
        "운전면허번호 11-22-123456-78\n"
        "여권번호 M12345678\n"
        "여권번호 M123A4567"
    )
    spans = KoreanDetector().detect(text)
    assert set(_texts(spans, Category.GOV_ID)) == {
        "900101-5234567",
        "11-22-123456-78",
        "M12345678",
        "M123A4567",
    }


def test_korean_rrn_frn_driver_passport_checksum_hardening():
    """Bare IDs need a valid checksum; labeled OCR damage stays accepted."""
    from redactor.detection.checksums import (
        korean_driver_license_ok,
        korean_foreigner_id_ok,
        korean_passport_ok,
        korean_resident_id_ok,
    )
    from redactor.detection.korean import KoreanDetector

    assert korean_resident_id_ok("900101-1000006")
    assert not korean_resident_id_ok("900101-1234567")
    assert korean_foreigner_id_ok("911124-5678906")
    assert not korean_foreigner_id_ok("911124-5678901")
    assert korean_driver_license_ok("11-22-123456-78")
    assert not korean_driver_license_ok("99-22-123456-78")
    assert korean_passport_ok("M12345678")
    assert korean_passport_ok("M123A4567")
    assert not korean_passport_ok("X12345678")

    det = KoreanDetector()
    # Bare checksum-valid and post-2020 (valid birth, random serial) fire;
    # impossible calendar dates still do not.
    bare = det.detect(
        "연락처 메모: 900101-1000006 및 911124-5678906 그리고 "
        "900101-1234567 그리고 991332-1234567"
    )
    ids = set(_texts(bare, Category.GOV_ID))
    assert "900101-1000006" in ids
    assert "911124-5678906" in ids
    assert "900101-1234567" in ids  # post-2020 shape (valid DOB, bad checksum)
    assert "991332-1234567" not in ids  # impossible month 33

    # Invalid region code rejected even with label.
    bad_driver = det.detect("운전면허번호 99-22-123456-78")
    assert "99-22-123456-78" not in _texts(bad_driver, Category.GOV_ID)


def test_korean_admin_dates_are_operative_dob_stays_personal():
    from redactor.detection.korean import KoreanDetector
    from redactor.models import Category

    text = (
        "시행일자 2024년 3월 1일\n"
        "감사기간 2024.04.01\n"
        "생년월일 1976.08.08"
    )
    spans = KoreanDetector().detect(text)
    assert "2024년 3월 1일" in _texts(spans, Category.DATE_OPERATIVE)
    assert "2024.04.01" in _texts(spans, Category.DATE_OPERATIVE)
    assert "1976.08.08" in _texts(spans, Category.DATE)
    assert "1976.08.08" not in _texts(spans, Category.DATE_OPERATIVE)


def test_unicode_fold_detects_fullwidth_korean_phone_and_rrn():
    from redactor.detection.korean import KoreanDetector

    # Fullwidth digits + fancy dash; detector folds then remaps to source.
    text = "전화 ０１０－１２３４－５６７８ 그리고 주민 ９００１０１－１０００００６"
    spans = KoreanDetector().detect(text)
    assert any(s.category is Category.PHONE for s in spans)
    assert any(s.category is Category.GOV_ID for s in spans)
    assert all(text[s.start : s.end] == s.text for s in spans)
    assert any("０１０" in s.text for s in spans if s.category is Category.PHONE)
    assert any("９００１０１" in s.text for s in spans if s.category is Category.GOV_ID)


def test_combined_risk_bumps_lone_person_when_gov_id_cooccurs():
    from redactor.detection.sensitivity import apply_combined_risk, sensitivity_for
    from redactor.models import Category, Sensitivity, Source, TextSpan

    person = TextSpan(
        start=0,
        end=3,
        text="Kim",
        category=Category.PERSON,
        confidence=0.5,
        sources=[Source.NER],
    )
    person = person.model_copy(update={"sensitivity": sensitivity_for(person)})
    assert person.sensitivity is Sensitivity.LOW

    alone = apply_combined_risk([person])
    assert alone[0].sensitivity is Sensitivity.LOW

    gov = TextSpan(
        start=10,
        end=24,
        text="900101-1000006",
        category=Category.GOV_ID,
        confidence=0.99,
        sources=[Source.REGEX],
        subtype="national_id",
    )
    gov = gov.model_copy(update={"sensitivity": sensitivity_for(gov)})
    bumped = apply_combined_risk([person, gov])
    assert bumped[0].sensitivity is Sensitivity.MEDIUM
    assert bumped[1].sensitivity is Sensitivity.HIGH


def test_korean_ocr_damaged_labeled_values_still_cover_the_full_region():
    from redactor.detection.korean import KoreanDetector

    text = (
        "보수는 세전 1,500,.000 원을 지급한다.\n"
        "주소 - 경기도 수원시 장안구 한빛로 8-1\n"
        "주민등록번호 - 90101 1234567"
    )
    spans = KoreanDetector().detect(text)

    assert _texts(spans, Category.AMOUNT) == ["1,500,.000 원"]
    assert _texts(spans, Category.ADDRESS) == ["경기도 수원시 장안구 한빛로 8-1"]
    assert _texts(spans, Category.GOV_ID) == ["90101 1234567"]


def test_korean_boilerplate_is_not_a_person_or_organization():
    from redactor.detection.korean import KoreanDetector

    text = "계약기간 비밀유지 업무내용 보수 지급 계약갱신"
    spans = KoreanDetector().detect(text)
    assert not _texts(spans, Category.PERSON)
    assert not _texts(spans, Category.ORG)


def test_nomination_form_detects_people_org_dates_and_unlabeled_address():
    from redactor.detection.korean import KoreanDetector

    text = (
        "수상후보자 알렉산더 모건\n"
        "새봄대학교 국제법률대학원 교수인 모건 교수님과 "
        "아내 에밀리 모건 여사는 푸른희망센터에서 봉사했다.\n"
        "성 명 김민준 직 위 대표\n"
        "생년월일 1976.08.08\n"
        "2026년 11월 출산 예정, 2015~2019 푸른희망센터 대표\n"
        "(자 택)경북 경주시 동천동 새봄로 21"
    )

    spans = KoreanDetector().detect(text)

    people = _texts(spans, Category.PERSON)
    assert "알렉산더 모건" in people
    assert "모건" in people
    assert "에밀리 모건" in people
    assert "김민준" in people
    organizations = _texts(spans, Category.ORG)
    assert "새봄대학교 국제법률대학원" in organizations
    assert "푸른희망센터" in organizations
    dates = _texts(spans, Category.DATE) + _texts(spans, Category.DATE_OPERATIVE)
    assert "1976.08.08" in dates
    assert "2026년 11월" in dates
    assert "2015~2019" in dates
    assert "경북 경주시 동천동 새봄로 21" in _texts(
        spans, Category.ADDRESS
    )


def test_korean_ner_skips_ascii_without_loading_model():
    """EN-only text must early-out before ko_core is loaded."""
    from redactor.detection.korean_ner import KoreanNerDetector

    det = KoreanNerDetector.__new__(KoreanNerDetector)
    det.model = "ko_core_news_sm"
    det.nlp = None
    det._load_failed = False

    def boom():
        raise AssertionError("KO model must not load for ASCII-only text")

    det._ensure_nlp = boom  # type: ignore[method-assign]
    assert det.detect("Alice Smith of Acme Corp.") == []
    assert det.nlp is None


def test_korean_ner_chunks_over_spacy_max():
    from redactor.detection.korean_ner import KoreanNerDetector

    det = KoreanNerDetector.__new__(KoreanNerDetector)
    det.model = "fake"
    det._load_failed = False
    sizes: list[int] = []

    class Spy:
        def __call__(self, text):
            sizes.append(len(text))
            if len(text) > 1_000_000:
                raise RuntimeError(f"E088: {len(text)}")
            return type("Doc", (), {"ents": []})()

    det.nlp = Spy()
    det.detect("가" * 1_000_001)
    assert sizes
    assert max(sizes) <= 1_000_000


def test_korean_ner_rejects_common_nouns_and_ascii_initials():
    from redactor.detection.korean_ner import KoreanNerDetector

    text = "임산부 문화적 임신 성장하여 이력서 성별 이민 임심중 강의 BK GS"

    class Ent:
        label_ = "PS"

        def __init__(self, value, start):
            self.text = value
            self.start_char = start
            self.end_char = start + len(value)
            self._tokens = [
                type("Token", (), {"pos_": "NOUN", "tag_": "ncn"})()
            ]

        def __iter__(self):
            return iter(self._tokens)

    class Nlp:
        def __call__(self, source):
            values = text.split()
            return type(
                "Doc",
                (),
                {"ents": [Ent(value, source.index(value)) for value in values]},
            )()

    detector = KoreanNerDetector.__new__(KoreanNerDetector)
    detector.nlp = Nlp()

    assert detector.detect(text) == []


def test_korean_ner_keeps_spaced_transliterated_and_contextual_native_names():
    from redactor.detection.korean_ner import KoreanNerDetector

    text = "수상후보자 알렉산더 모건\n성 명 김민준"

    class Ent:
        label_ = "PS"

        def __init__(self, value):
            self.text = value
            self.start_char = text.index(value)
            self.end_char = self.start_char + len(value)
            self._tokens = [
                type("Token", (), {"pos_": "PROPN", "tag_": "nq"})()
                for _part in value.split()
            ]

        def __iter__(self):
            return iter(self._tokens)

    class Nlp:
        def __call__(self, _source):
            return type(
                "Doc", (), {"ents": [Ent("알렉산더 모건"), Ent("김민준")]}
            )()

    detector = KoreanNerDetector.__new__(KoreanNerDetector)
    detector.nlp = Nlp()

    assert _texts(detector.detect(text), Category.PERSON) == [
        "알렉산더 모건",
        "김민준",
    ]


def test_korean_ner_accepts_center_location_label_as_an_organization():
    from redactor.detection.korean_ner import KoreanNerDetector

    text = "푸른희망센터에서 봉사했다."

    class Ent:
        text = "푸른희망센터"
        label_ = "LC"
        start_char = 0
        end_char = len("푸른희망센터")

        def __iter__(self):
            return iter(
                [type("Token", (), {"pos_": "NOUN", "tag_": "ncn"})()]
            )

    class Nlp:
        def __call__(self, _source):
            return type("Doc", (), {"ents": [Ent()]})()

    detector = KoreanNerDetector.__new__(KoreanNerDetector)
    detector.nlp = Nlp()

    assert _texts(detector.detect(text), Category.ORG) == ["푸른희망센터"]


def test_bilingual_heading_detects_the_korean_person_name():
    from redactor.detection.korean import KoreanDetector

    text = "알렉산더 모건 (Alexander Morgan)\n변호사 | 전직 법학 교수"

    spans = KoreanDetector().detect(text)

    assert set(_texts(spans, Category.PERSON)) == {
        "알렉산더 모건",
        "Alexander Morgan",
    }


def test_korean_entity_boundaries_remove_particles_and_following_prose():
    from redactor.detection.korean import trim_korean_entity

    for surface, expected in (
        ("김민준은", "김민준"),
        ("Helen Carter는", "Helen Carter"),
        ("Northwind Institute의 졸업생", "Northwind Institute"),
    ):
        start, end = trim_korean_entity(surface, 0, len(surface))
        assert surface[start:end] == expected


def test_korean_verbs_and_descriptive_clauses_are_not_entities():
    from redactor.detection.korean import is_korean_entity_candidate

    for phrase in (
        "역할을 수행했다",
        "업무를 수행하는 역할",
        "계약이 종료된다",
        "Northwind Institute의 졸업생·전직",
    ):
        assert not is_korean_entity_candidate(phrase, Category.PERSON)
        assert not is_korean_entity_candidate(phrase, Category.ORG)


def test_korean_ner_rejects_places_and_descriptive_groups():
    from redactor.detection.korean import is_korean_entity_candidate

    assert not is_korean_entity_candidate("앨라배마", Category.PERSON)
    for phrase in ("미 양국", "한국 보수진영", "미국 기독교"):
        assert not is_korean_entity_candidate(phrase, Category.ORG)
    for organization in ("앨라배마 주 대법원", "새길당", "새봄법률센터", "미국 법무부"):
        assert is_korean_entity_candidate(organization, Category.ORG)


def test_mixed_korean_english_institution_is_one_organization():
    from redactor.detection.engine import build_engine

    spans = build_engine("deterministic").detect(
        "Northwind Institute의 졸업생으로 활동했다."
    )

    assert any(
        span.text == "Northwind Institute" and span.category is Category.ORG
        for span in spans
    )
    assert not any(span.category is Category.PERSON for span in spans)


def test_mixed_korean_english_person_keeps_name_and_drops_particle():
    from redactor.detection.engine import build_engine

    spans = build_engine("deterministic").detect("Helen Carter는 판사로 근무했다.")

    assert any(
        span.text == "Helen Carter" and span.category is Category.PERSON
        for span in spans
    )
    assert not any("는" in span.text for span in spans if span.category is Category.PERSON)


def test_english_ner_does_not_turn_korean_suffixed_institution_into_people():
    from redactor.detection.ner import NerDetector

    text = "Northwind Institute의 졸업생·전직 임원이다. Institute는 교육기관이다."

    class Ent:
        label_ = "PERSON"

        def __init__(self, start, end):
            self.start_char = start
            self.end_char = end

    class Nlp:
        def __call__(self, _text):
            return type(
                "Doc", (),
                {"ents": [Ent(0, text.index(" 임원")), Ent(text.index("Institute는"), len(text))]},
            )()

    detector = NerDetector.__new__(NerDetector)
    detector.nlp = Nlp()
    spans = detector.detect(text)

    assert any(
        span.text == "Northwind Institute" and span.category is Category.ORG
        for span in spans
    )
    assert not any(span.category is Category.PERSON for span in spans)
    assert not any(span.text == "Institute" for span in spans)


def test_korean_ner_trims_particle_and_rejects_verb_entity():
    from redactor.detection.korean_ner import KoreanNerDetector

    class Ent:
        def __init__(self, text, label, start, end, tags):
            self.text = text
            self.label_ = label
            self.start_char = start
            self.end_char = end
            self._tokens = [type("Token", (), {"pos_": p, "tag_": t})() for p, t in tags]

        def __iter__(self):
            return iter(self._tokens)

    class Nlp:
        def __call__(self, text):
            return type(
                "Doc",
                (),
                {
                    "ents": [
                        Ent("김민준은", "PS", 0, 4, [("PROPN", "NNP"), ("ADP", "JX")]),
                        Ent("역할을 수행했다", "PS", 5, len(text), [("VERB", "VV")]),
                    ]
                },
            )()

    detector = KoreanNerDetector.__new__(KoreanNerDetector)
    detector.nlp = Nlp()
    spans = detector.detect("김민준은 역할을 수행했다")

    assert _texts(spans, Category.PERSON) == ["김민준"]


def test_standard_engine_includes_korean_detector(monkeypatch):
    """Registration check without loading heavyweight spaCy models."""
    import redactor.detection.engine as engine_module

    class EmptyNer:
        def __init__(self, _model):
            pass

        def detect(self, _text):
            return []

    monkeypatch.setattr("redactor.detection.ner.NerDetector", EmptyNer)
    engine = engine_module.build_engine("deterministic")
    spans = engine.detect("성명: 김민준")
    assert "김민준" in _texts(spans, Category.PERSON)


def test_labeled_korean_id_beats_overlapping_phone_shape(monkeypatch):
    import redactor.detection.engine as engine_module

    class EmptyNer:
        def __init__(self, _model):
            pass

        def detect(self, _text):
            return []

    monkeypatch.setattr("redactor.detection.ner.NerDetector", EmptyNer)
    spans = engine_module.build_engine("deterministic").detect(
        "주민등록번호 - 90101 23456"
    )

    assert _texts(spans, Category.GOV_ID) == ["90101 23456"]
    assert not _texts(spans, Category.PHONE)


def test_reverse_bilingual_paren_detects_hangul_name():
    """English name with Korean paren — Hangul must not be excluded from CJK ranges."""
    from redactor.detection.patterns import PatternDetector

    spans = PatternDetector().detect("John Smith (존 스미스) signed the NDA.")
    assert "존 스미스" in _texts(spans, Category.PERSON)


def test_korean_detector_reverse_bilingual_compact_name():
    from redactor.detection.korean import KoreanDetector

    spans = KoreanDetector().detect(
        "담당 변호사 John Smith (김민준)이 계약을 검토했다."
    )
    assert "김민준" in _texts(spans, Category.PERSON)


def test_korean_defined_term_alias_is_emitted_and_role_alias_is_not():
    from redactor.detection.korean import KoreanDetector

    text = (
        "김민준(이하 '모건')과 주식회사 새봄(이하 '인턴')은 계약을 체결한다.\n"
        "모건은 인턴에게 업무를 지시한다."
    )
    spans = KoreanDetector().detect(text)
    persons = _texts(spans, Category.PERSON)
    orgs = _texts(spans, Category.ORG)

    assert "김민준" in persons
    assert "모건" in persons
    assert "주식회사 새봄" in orgs or "새봄" in orgs
    # Distinctive party alias is emitted; role word is not.
    assert "인턴" not in persons
    assert "인턴" not in orgs


def test_abbreviated_company_suffix_is_an_organization():
    from redactor.detection.korean import KoreanDetector

    spans = KoreanDetector().detect(
        "집합투자업자는 미래에셋자산운용(주)와 미래에셋자산운용㈜이다."
    )
    orgs = _texts(spans, Category.ORG)
    assert any("미래에셋자산운용(주)" in org for org in orgs)
    assert any("미래에셋자산운용㈜" in org for org in orgs)


def test_table_newline_after_a_role_is_not_a_person():
    from redactor.detection.korean import KoreanDetector

    missed = KoreanDetector().detect("연금저축계좌의 가입자\n해당사항 없음")
    assert "해당사항" not in _texts(missed, Category.PERSON)
    kept = KoreanDetector().detect("가입자 홍길동이 서명한다. 가입자: 김민준")
    persons = _texts(kept, Category.PERSON)
    assert "홍길동" in persons
    assert "김민준" in persons


def test_defined_financial_term_is_not_a_person():
    from redactor.detection.korean import KoreanDetector

    spans = KoreanDetector().detect('차감한 금액(이하 "순자산총액"이라 한다)')
    assert "금액" not in _texts(spans, Category.PERSON)
    assert "순자산총액" not in _texts(spans, Category.PERSON)
    assert "금액" not in _texts(spans, Category.ORG)
    assert "순자산총액" not in _texts(spans, Category.ORG)


def test_parenthetical_fund_code_is_not_an_organization():
    from redactor.detection.korean import KoreanDetector

    spans = KoreanDetector().detect("(금융투자협회 펀드코드 : AZ732)")
    orgs = _texts(spans, Category.ORG)
    assert not any(org.startswith("(") for org in orgs)
    assert "금융투자협회" not in orgs
    private = KoreanDetector().detect("본 회의는 한빛협회.")
    assert any("한빛협회" in org for org in _texts(private, Category.ORG))
    continued = KoreanDetector().detect("주요 여행사 및 관광협회\n중앙회 등")
    assert "관광협회" not in _texts(continued, Category.ORG)


def test_leading_company_mark_is_an_organization():
    from redactor.detection.korean import KoreanDetector

    spans = KoreanDetector().detect(
        "신탁업자 ㈜한국씨티은행\x0c미래에셋연금차이나배당커버드콜액티브증권자투자신탁\n"
        "신탁업자인 ㈜한국씨티은행이 수행한다."
    )
    orgs = _texts(spans, Category.ORG)
    assert sum("한국씨티은행" in org for org in orgs) >= 2
    assert not any("미래에셋" in org for org in orgs)


def test_article_title_is_not_a_person():
    from redactor.detection.engine import build_engine

    spans = build_engine("deterministic").detect(
        "제8조 (신탁금의 납입) 추가투자신탁금을 납입하여야 한다."
    )
    assert "신탁금" not in _texts(spans, Category.PERSON)


def test_clause_title_is_not_copied_through_the_document():
    from redactor.detection.engine import build_engine

    spans = build_engine("deterministic").detect(
        "제11조 (수익증권의 양도) 수익자는 이 투자신탁의 수익증권을 양도할 수 있다. "
        "제29조 (투자신탁의 회계기간) 이 투자신탁의 회계기간은 다음과 같다."
    )
    persons = _texts(spans, Category.PERSON)
    assert "수익증권" not in persons
    assert "투자신탁" not in persons


def test_trust_role_labels_are_not_parties():
    from redactor.detection.engine import build_engine

    spans = build_engine("deterministic").detect(
        "집합투자업자 미래에셋자산운용(주)\n"
        "신탁업자 ㈜한국씨티은행\n"
        "판매회사의 영업일을 말한다. 일반사무관리회사가 계산한다."
    )
    surfaces = _texts(spans, Category.PERSON) + _texts(spans, Category.ORG)
    assert "신탁업자" not in surfaces
    assert "판매회사" not in surfaces
    assert "일반사무관리회사" not in surfaces
    assert any("한국씨티은행" in surface for surface in surfaces)
    assert any("미래에셋자산운용" in surface for surface in surfaces)


def test_fund_par_value_is_not_an_amount():
    from redactor.detection.korean import KoreanDetector

    spans = KoreanDetector().detect(
        "원본의 가액은 1좌당 1원을 기준으로 한다. "
        "기준가격은 1좌를 1원으로 하여 1000원으로 공고한다. "
        "보수는 세전 1,500,000원을 지급한다."
    )
    amounts = _texts(spans, Category.AMOUNT)
    assert not any(amount.replace(" ", "") in {"1원", "1000원"} for amount in amounts)
    assert "1,500,000원" in amounts


def test_korean_alias_propagates_document_wide():
    from redactor.detection.engine import HybridDetector
    from redactor.detection.korean import KoreanDetector
    from redactor.detection.patterns import PatternDetector
    from redactor.detection.structure import StructureDetector

    text = (
        "김민준(이하 '모건')은 법무법인 한빛과 계약한다.\n"
        "모건은 한빛에 자료를 제출한다."
    )
    spans = HybridDetector(
        [PatternDetector(), StructureDetector(), KoreanDetector()]
    ).detect(text)
    persons = _texts(spans, Category.PERSON)
    assert "김민준" in persons
    assert persons.count("모건") >= 2


def test_suffix_last_korean_legal_org():
    from redactor.detection.korean import KoreanDetector

    spans = KoreanDetector().detect(
        "삼성전자 주식회사와 LG전자 주식회사는 공급계약을 체결한다."
    )
    orgs = _texts(spans, Category.ORG)
    assert "삼성전자 주식회사" in orgs
    assert "LG전자 주식회사" in orgs


def test_korean_landline_and_labeled_phone():
    from redactor.detection.korean import KoreanDetector

    text = (
        "연락처: 02-123-4567\n"
        "전화번호 031-1234-5678\n"
        "휴대폰 010-9876-5432"
    )
    spans = KoreanDetector().detect(text)
    phones = _texts(spans, Category.PHONE)
    assert "02-123-4567" in phones
    assert "031-1234-5678" in phones
    assert "010-9876-5432" in phones


def test_korean_phone_shapes_detected_in_english_only_document():
    """KoreanDetector early-exits without Hangul; PatternDetector must still catch KR phones."""
    from redactor.detection.engine import build_engine

    text = (
        "Please call the Seoul office at 02-123-4567 or mobile 010-9876-5432. "
        "US backup: (503) 555-0147."
    )
    assert not re.search(r"[가-힣]", text)
    spans = build_engine("deterministic").detect(text)
    phones = _texts(spans, Category.PHONE)
    assert "02-123-4567" in phones
    assert "010-9876-5432" in phones
    assert "(503) 555-0147" in phones


def test_korean_preamble_parties_without_hereinafter():
    from redactor.detection.korean import KoreanDetector

    text = "주식회사 한빛과 김민준 간에 다음과 같이 용역계약을 체결한다."
    spans = KoreanDetector().detect(text)
    assert "주식회사 한빛" in _texts(spans, Category.ORG)
    assert "김민준" in _texts(spans, Category.PERSON)


def test_suffix_org_does_not_treat_clause_words_as_company_names():
    from redactor.detection.korean import KoreanDetector

    spans = KoreanDetector().detect(
        "본 계약은 주식회사 한빛과 관련된다. LG전자 주식회사는 참여한다."
    )
    orgs = _texts(spans, Category.ORG)
    assert "계약" not in orgs
    assert "LG전자 주식회사" in orgs


def test_latin_entity_korean_alias_is_emitted():
    from redactor.detection.korean import KoreanDetector

    spans = KoreanDetector().detect(
        "Helen Carter(이하 '카터')는 자문한다. 카터는 보고서를 제출한다."
    )
    persons = _texts(spans, Category.PERSON)
    assert "Helen Carter" in persons
    assert persons.count("카터") >= 2


def test_mixed_script_org_survives_engine_trim():
    from redactor.detection.engine import HybridDetector
    from redactor.detection.korean import KoreanDetector
    from redactor.detection.patterns import PatternDetector
    from redactor.detection.structure import StructureDetector

    spans = HybridDetector(
        [PatternDetector(), StructureDetector(), KoreanDetector()]
    ).detect("LG전자 주식회사는 공급계약을 체결한다.")
    assert "LG전자 주식회사" in _texts(spans, Category.ORG)
    assert "LG" not in _texts(spans, Category.ORG)


def test_ko_held_out_corpus_meets_recall_precision_floor():
    """Gate across all Korean held-out docs (admin, employment, lease, OCR, hybrid)."""
    from pathlib import Path

    from redactor.detection.engine import build_engine
    from redactor.evaluation import evaluate_corpus

    held_out = Path(__file__).parent / "corpus" / "held_out"
    engine = build_engine("deterministic")
    result = evaluate_corpus(held_out, engine, recursive=True)
    ko_docs = [d for d in result.docs if d.name.startswith("ko_")]
    assert len(ko_docs) >= 4, f"expected multiple ko_* docs, got {[d.name for d in ko_docs]}"

    caught = sum(d.caught for d in ko_docs)
    total = sum(d.total for d in ko_docs)
    fps = sum(d.false_positives for d in ko_docs)
    recall = caught / total if total else 0.0
    precision = caught / (caught + fps) if (caught + fps) else 0.0
    negatives_hit = sorted({n for d in ko_docs for n in d.negatives_hit})
    misses = {d.name: d.missed for d in ko_docs if d.missed}
    misclassed = {d.name: d.misclassed for d in ko_docs if d.misclassed}

    assert recall >= 0.85, (
        f"ko held-out recall {recall:.3f}; misses={misses}; misclassed={misclassed}"
    )
    assert precision >= 0.70, (
        f"ko held-out precision {precision:.3f}; per-doc fps="
        f"{ {d.name: d.false_positives for d in ko_docs if d.false_positives} }"
    )
    assert not negatives_hit, f"negatives hit: {negatives_hit}"


def test_korean_business_reg_checksum_matches_upstream_goldens():
    """Port of the MIT-licensed Brn recognizer checksum cases."""
    from redactor.detection.checksums import korean_business_reg_ok

    assert korean_business_reg_ok("104-86-56659")
    assert korean_business_reg_ok("1048656659")
    assert korean_business_reg_ok("104-82-13138")
    assert not korean_business_reg_ok("104-86-56658")  # bad check digit
    assert not korean_business_reg_ok("110-81-4127")  # too short
    assert not korean_business_reg_ok("123-45-67890")
    assert not korean_business_reg_ok("0000000000")


def test_korean_detector_emits_checksummed_business_reg_numbers():
    from redactor.detection.korean import KoreanDetector

    text = (
        "사업자등록번호: 104-86-56659\n"
        "사업자번호 1048656659\n"
        "위탁사 BRN 104-82-13138\n"
        "잘못된 번호 104-86-56658\n"
        "임의숫자 123-45-67890"
    )
    spans = KoreanDetector().detect(text)
    ids = _texts(spans, Category.GOV_ID)
    assert "104-86-56659" in ids
    assert "1048656659" in ids
    assert "104-82-13138" in ids
    assert "104-86-56658" not in ids
    assert "123-45-67890" not in ids


def test_bare_hyphenated_business_reg_without_label_still_detected():
    """3-2-5 shape + checksum is distinctive enough without a cue label."""
    from redactor.detection.korean import KoreanDetector

    spans = KoreanDetector().detect(
        "공급계약서 본문에 104-86-56659 가 기재되어 있다."
    )
    assert "104-86-56659" in _texts(spans, Category.GOV_ID)


def test_email_survives_hangul_particle_and_sentence_period():
    from redactor.detection.patterns import PatternDetector

    hangul = PatternDetector().detect("회신 주소는 user@daum.net로 보내주세요")
    assert "user@daum.net" in _texts(hangul, Category.EMAIL)

    period = PatternDetector().detect("Notices: m.ellison@acme.example. Thanks.")
    assert "m.ellison@acme.example" in _texts(period, Category.EMAIL)


def test_bare_korean_passport_driver_and_bank_account():
    from redactor.detection.korean import KoreanDetector

    text = (
        "확인 M41448417 및 20-46-450536-94\n"
        "이체 315-72-316311\n"
        "계좌 6738-636-494314\n"
        "이체 442010-47-438750\n"
        "휴대폰 010-1234-5678"
    )
    spans = KoreanDetector().detect(text)
    assert "M41448417" in _texts(spans, Category.GOV_ID)
    assert "20-46-450536-94" in _texts(spans, Category.GOV_ID)
    assert "315-72-316311" in _texts(spans, Category.BANK)
    assert "6738-636-494314" in _texts(spans, Category.BANK)
    assert "442010-47-438750" in _texts(spans, Category.BANK)
    assert "010-1234-5678" in _texts(spans, Category.PHONE)
    assert "315-72-316311" not in _texts(spans, Category.PHONE)
    assert "442010-47-438750" not in _texts(spans, Category.PHONE)


def test_korean_street_with_glued_번길_and_dong_paren():
    from redactor.detection.korean import KoreanDetector

    text = (
        "주소: 경기도 하남시 산곡동로66번길 97(하산곡동)\n"
        "본사 경상남도 창원시 마산합포구 완월서2길 14(완월동)"
    )
    addrs = _texts(KoreanDetector().detect(text), Category.ADDRESS)
    assert any("산곡동로66번길 97(하산곡동)" in a for a in addrs)
    assert any("완월서2길 14(완월동)" in a for a in addrs)


def test_short_year_dob_and_hangul_adjacent_ipv4():
    from redactor.detection.engine import build_engine

    text = (
        "생년월일: 87년 8월 16일\n"
        "서버 192.168.78.5에서 다운로드"
    )
    spans = build_engine("deterministic").detect(text)
    assert "87년 8월 16일" in _texts(spans, Category.DATE)
    assert "192.168.78.5" in _texts(spans, Category.IP)


def test_post_2020_rrn_shape_without_checksum():
    from redactor.detection.checksums import (
        korean_resident_id_ok,
        korean_resident_or_foreigner_plausible,
        korean_rrn_birth_ok,
    )

    assert not korean_resident_id_ok("900101-1234567")
    assert korean_rrn_birth_ok("900101-1234567")
    assert korean_resident_or_foreigner_plausible("900101-1234567")
    assert not korean_resident_or_foreigner_plausible("991332-1234567")


def test_hanja_and_romanization_link_as_same_person():
    from redactor.detection.entities import enrich_entities
    from redactor.detection.korean import KoreanDetector
    from redactor.detection.korean_names import hanja_to_hangul, person_canonical_key
    from redactor.models import Category, Source, TextSpan

    assert hanja_to_hangul("洪吉童") == "홍길동"
    assert hanja_to_hangul("金鎬") == "김호"
    assert hanja_to_hangul("李杰") == "이걸"
    assert person_canonical_key("홍길동") == person_canonical_key("Hong Gildong")
    assert person_canonical_key("洪吉童") == person_canonical_key("홍길동")

    text = "신청인: 홍길동(洪吉童)\n홍길동 (Hong Gildong)"
    spans = KoreanDetector().detect(text)
    people = [s for s in spans if s.category is Category.PERSON]
    assert {"홍길동", "洪吉童", "Hong Gildong"} <= {s.text for s in people}
    enriched = enrich_entities(text, people)
    keys = {s.entity_key for s in enriched}
    assert len(keys) == 1


def test_expanded_census_surnames_link_as_same_person():
    """Top-100 2015 Statistics Korea census surnames + homophone Hanja variants.

    These are our own coverage additions beyond ko-pii's top-45; they must
    link as the same person via Hanja↔Hangul romanization.
    """
    from redactor.detection.korean_names import hanja_to_hangul, person_canonical_key

    # Homophone variants: same Hangul, different Hanja.
    assert hanja_to_hangul("丁鎬") == "정호"
    assert hanja_to_hangul("劉永") == "유영"
    assert hanja_to_hangul("兪永") == "유영"
    assert hanja_to_hangul("辛鎬") == "신호"
    assert hanja_to_hangul("愼永") == "신영"
    # New top-100 surnames (ranks 46-100 of the 2015 census).
    assert hanja_to_hangul("田鎬") == "전호"
    assert hanja_to_hangul("陳永") == "진영"
    assert hanja_to_hangul("嚴鎬") == "엄호"
    assert hanja_to_hangul("魯永") == "노영"
    assert hanja_to_hangul("周永") == "주영"
    # Compound surnames still work.
    assert hanja_to_hangul("諸葛明") == "제갈명"
    # Same-person linking across the expanded set.
    assert person_canonical_key("丁鎬") == person_canonical_key("정호")
    assert person_canonical_key("劉永") == person_canonical_key("유영")
    assert person_canonical_key("兪永") == person_canonical_key("유영")


def test_korean_person_context_covers_form_and_payee_labels():
    from redactor.detection.korean import has_korean_person_context

    text = "예금주 박지훈 입금\n원고 김민준 청구"
    payee = text.index("박지훈")
    plaintiff = text.index("김민준")
    assert has_korean_person_context(text, payee, payee + len("박지훈"))
    assert has_korean_person_context(text, plaintiff, plaintiff + len("김민준"))


def test_spaced_ocr_rrn_digits_fold_and_detect():
    from redactor.detection.korean import KoreanDetector

    text = "주민등록번호 9 0 0 1 0 1 - 1 0 0 0 0 0 6"
    spans = KoreanDetector().detect(text)
    ids = _texts(spans, Category.GOV_ID)
    assert any("9 0 0 1 0 1" in value for value in ids)
    assert all(text[s.start : s.end] == s.text for s in spans)


def test_labeled_person_rejects_particle_glued_to_label():
    from redactor.detection.korean import KoreanDetector

    spans = KoreanDetector().detect(
        "정보 유출 시 피해 당사자에게 abuse@example.com으로 통지한다.\n"
        "예금주 박지훈\n원고: 한서윤"
    )
    people = set(_texts(spans, Category.PERSON))
    assert "에게" not in people
    assert {"박지훈", "한서윤"} <= people


def test_chat_speaker_and_team_org_cues():
    from redactor.detection.korean import KoreanDetector

    text = "김민준: 확인했습니다.\n이번 인사팀 예산안입니다."
    spans = KoreanDetector().detect(text)
    assert "김민준" in _texts(spans, Category.PERSON)
    assert "인사팀" in _texts(spans, Category.ORG)


def test_payment_deadline_iso_date_is_operative():
    from redactor.detection.engine import build_engine

    text = "계좌(315-72-316311)로 2024-06-30 이내에 입금될 예정입니다."
    spans = build_engine("deterministic").detect(text)
    assert "2024-06-30" in _texts(spans, Category.DATE_OPERATIVE)
    assert "2024-06-30" not in _texts(spans, Category.DATE)


def test_expanded_form_labels_detect_complainant_names():
    from redactor.detection.korean import KoreanDetector

    text = "신고인: 박도윤\n피의자: 강현우\n성함: 이수진"
    people = set(_texts(KoreanDetector().detect(text), Category.PERSON))
    assert {"박도윤", "강현우", "이수진"} <= people


def test_business_reg_subtype_and_fake_preserve_checksum(tmp_path):
    from redactor.detection.entities import enrich_entities
    from redactor.models import Category, Source, TextSpan
    from redactor.pseudonyms import PseudonymVault
    from redactor.detection.checksums import korean_business_reg_ok

    text = "사업자등록번호 104-86-56659"
    span = TextSpan(
        start=text.index("104"),
        end=text.index("104") + len("104-86-56659"),
        text="104-86-56659",
        category=Category.GOV_ID,
        confidence=0.99,
        sources=[Source.REGEX],
    )
    enriched = enrich_entities(text, [span])[0]
    assert enriched.subtype == "business_reg"

    vault = PseudonymVault(tmp_path / "vault.json")
    fake = vault.get_or_create(
        "104-86-56659", Category.GOV_ID, subtype="business_reg"
    )
    assert fake != "104-86-56659"
    assert korean_business_reg_ok(fake)
    assert re.fullmatch(r"\d{3}-\d{2}-\d{5}", fake)


def test_chat_speaker_rejects_lease_form_label():
    """Form labels like 임대기간: must not become person via chat-speaker path."""
    from redactor.detection.engine import build_engine
    from redactor.models import Category

    text = (
        "갑과 을은 다음과 같이 임대차 계약을 체결한다.\n"
        "보증금: 50,000,000원\n월차임: 2,500,000원\n"
        "임대기간: 2026년 3월 1일부터 2028년 2월 28일까지\n"
        "김민수: 내일 입금하겠습니다.\n"
    )
    people = [
        s.text
        for s in build_engine("deterministic").detect(text)
        if s.category is Category.PERSON
    ]
    assert "임대기간" not in people
    assert "월차임" not in people
    assert "보증금" not in people
    assert "김민수" in people


def test_agency_role_pair_is_not_a_person_and_does_not_propagate():
    """공급업자/대리점 are roles. A later copy must not be propagated."""
    from redactor.detection.engine import build_engine

    text = (
        "이 계약서는 공급업자와 대리점 사이의 거래이다. "
        "양 당사자 사이의 의무와 당사자 간의 합의. "
        "공급업자는 대리점에게 상품을 공급한다.\n"
        "주소 :\n"
        "대표자 성명 : (인)\n"
        "김철수와 박영희 사이에 체결한다.\n"
        "주소: 서울특별시 강남구 테헤란로 123"
    )
    spans = build_engine("deterministic").detect(text)
    people = [s.text for s in spans if s.category is Category.PERSON]
    addresses = [s.text for s in spans if s.category is Category.ADDRESS]
    assert "공급업자" not in people
    assert "대리점" not in people
    assert "사이" not in people
    assert "간의" not in people
    assert "의무" not in people
    assert "김철수" in people
    assert "박영희" in people
    assert not any("대표자 성명" in address for address in addresses)
    assert any("테헤란로 123" in address for address in addresses)

