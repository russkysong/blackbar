"""Boundary regressions for addresses, organizations and Korean names."""

import re

import pytest

from redactor.config import Settings
from redactor.detection.engine import build_engine
from redactor.models import Category


def _detect(text, category):
    engine = build_engine(
        "deterministic", Settings(gliner_enabled=False, presidio_enabled=False)
    )
    return [s.text for s in engine.detect(text) if s.category is category]


def test_korean_road_address_keeps_floor_and_unit():
    text = (
        "Send the originals to 광주광역시 북구 무등로 204, 9층 902호.\n"
        "Copies go to 울산광역시 남구 삼산로 17, 비동 1203호 by courier.\n"
        "Storage: 대구광역시 수성구 달구벌대로 2450, 4층"
    )
    assert _detect(text, Category.ADDRESS) == [
        "광주광역시 북구 무등로 204, 9층 902호",
        "울산광역시 남구 삼산로 17, 비동 1203호",
        "대구광역시 수성구 달구벌대로 2450, 4층",
    ]


def test_korean_road_address_does_not_take_following_prose():
    text = "본점은 대구광역시 수성구 달구벌대로 2450, 행동 강령은 별지로 정한다."
    assert _detect(text, Category.ADDRESS) == ["대구광역시 수성구 달구벌대로 2450"]


def test_postal_address_keeps_trailing_country():
    text = (
        "매도인의 주소는 410 Alder Street, Suite 12, Portland, OR 97205, USA이다.\n"
        "보증인의 주소는 Flat 9, 4 Larch Lane, Leeds LS1 4AP, United Kingdom이다.\n"
        "Ship to 88 Birch Avenue, Denver, CO 80202, United States of America."
    )
    assert _detect(text, Category.ADDRESS) == [
        "410 Alder Street, Suite 12, Portland, OR 97205, USA",
        "Flat 9, 4 Larch Lane, Leeds LS1 4AP, United Kingdom",
        "88 Birch Avenue, Denver, CO 80202, United States of America",
    ]


def test_postal_address_country_needs_the_comma_continuation():
    text = "Mail it to 88 Birch Avenue, Denver, CO 80202. USA counsel will reply."
    assert _detect(text, Category.ADDRESS) == ["88 Birch Avenue, Denver, CO 80202"]


def test_romanized_korean_address_inside_korean_sentence():
    text = (
        "송달 장소는 Room 803, 77 Mapo-daero, Mapo-gu, Seoul 04158, Republic of Korea로 한다.\n"
        "창고: 5F, Saebom Building, 12 Dosan-daero, Gangnam-gu, Seoul 06040, Korea\n"
        "Branch office:\n9, World Cup buk-ro, Mapo-gu\nSeoul 03925, South Korea\n"
    )
    assert _detect(text, Category.ADDRESS) == [
        "Room 803, 77 Mapo-daero, Mapo-gu, Seoul 04158, Republic of Korea",
        "5F, Saebom Building, 12 Dosan-daero, Gangnam-gu, Seoul 06040, Korea",
        "9, World Cup buk-ro, Mapo-gu\nSeoul 03925, South Korea",
    ]
    assert _detect(text, Category.PERSON) == []


def test_org_drops_leading_party_role_word():
    text = (
        "Lender Kestrel Ridge Capital LLC advances the loan to Borrower "
        "Tamsin & Holt LLP.\nSeller Wexcombe Marine Ltd. delivers the vessel."
    )
    assert _detect(text, Category.ORG) == [
        "Kestrel Ridge Capital LLC",
        "Tamsin & Holt LLP",
        "Wexcombe Marine Ltd.",
    ]


def test_org_keeps_role_word_that_is_the_whole_stem():
    assert _detect("Payment is due to Customer Bank Inc. on demand.", Category.ORG) == [
        "Customer Bank Inc."
    ]


def test_korean_legal_form_does_not_attach_to_preceding_prose():
    text = (
        "양 당사자는 아래와 같이 약정한다.\n"
        "주식회사 가온들물류는 화물을 운송한다.\n"
        "The carrier shall invoice and 주식회사 가온들물류 shall pay.\n"
        "수탁자는 늘해랑운수 주식회사이다."
    )
    assert _detect(text, Category.ORG) == [
        "주식회사 가온들물류",
        "주식회사 가온들물류",
        "늘해랑운수 주식회사",
    ]


def test_korean_prefix_company_excludes_sentence_period():
    text = "The goods are delivered to 주식회사 가온들물류. Title passes on delivery."
    assert _detect(text, Category.ORG) == ["주식회사 가온들물류"]


def test_korean_contract_role_labels_introduce_person_names():
    text = (
        "입회인 사공유나는 계약 체결을 지켜보았다.\n"
        "대표이사 독고태린과 매수인 마서준에게 각 1부를 교부한다.\n"
        "양도인 어진솔 역시 같은 의무를 진다."
    )
    assert _detect(text, Category.PERSON) == ["사공유나", "독고태린", "마서준", "어진솔"]


def test_korean_role_label_followed_by_prose_is_not_a_person():
    text = "매수인 또는 양도인 모두에게 통지한다. 대표이사 선임은 이사회가 정한다."
    assert _detect(text, Category.PERSON) == []


def test_korean_role_field_label_is_not_a_chat_speaker():
    text = "납품 확인\n인도자: 마서준\n인수자: 어진솔\n"
    assert _detect(text, Category.PERSON) == ["마서준", "어진솔"]


def test_english_signature_labels_introduce_korean_names():
    text = (
        "Signed by: 사공유나 for and on behalf of the Seller.\n"
        "Authorized signatory: 독고태린\n"
        "Attention: 마서준"
    )
    assert _detect(text, Category.PERSON) == ["사공유나", "독고태린", "마서준"]


def test_attention_line_naming_a_unit_is_not_a_person():
    text = (
        "Attention: Claims Department\nReplies go to the mail room.\n"
        "Attn: Procurement Team\n"
        "Attention: Dana Whitlock\n"
    )
    assert _detect(text, Category.PERSON) == ["Dana Whitlock"]


def test_party_field_value_is_an_organization_bounded_by_its_line():
    text = (
        "Supplier: Thornwick\n"
        "Purchaser: Heron Vale Group\n"
        "Invoices sent by Thornwick are final.\n"
        "Tenant: Dana Whitlock\n"
    )
    assert _detect(text, Category.ORG) == ["Thornwick", "Heron Vale Group", "Thornwick"]
    assert _detect(text, Category.PERSON) == ["Dana Whitlock"]


def test_wrapped_organization_name_stays_whole():
    text = "The carrier is Transcontinental Maritime\nLogistics Corporation, a Delaware company."
    assert _detect(text, Category.ORG) == ["Transcontinental Maritime\nLogistics Corporation"]


def _model_address(text, surface):
    from types import SimpleNamespace

    from redactor.detection.gliner import GlinerDetector

    start = text.index(surface)
    entity = dict(start=start, end=start + len(surface), text=surface, score=0.9, label="address")
    # The optional gliner package is absent in CI; only the adapter is under test.
    detector = GlinerDetector.__new__(GlinerDetector)
    detector.threshold = 0.5
    detector.profile = "entities"
    detector.model = SimpleNamespace(predict_entities=lambda *args, **kwargs: [entity])
    return [s.text for s in detector.detect(text) if s.category is Category.ADDRESS]


def test_model_address_naming_only_a_company_office_is_dropped():
    text = "서류는 (주)가온들물류 본점으로 보낸다."
    assert _model_address(text, "(주)가온들물류 본점") == []


def test_model_address_with_a_street_number_is_kept():
    text = "서류는 서울특별시 중구 세종대로 110으로 보낸다."
    assert _model_address(text, "서울특별시 중구 세종대로 110") == ["서울특별시 중구 세종대로 110"]


def test_common_given_names_mark_unlabelled_english_names():
    text = (
        "The file was handed to Nathan Brook after Lucy Farrow signed it; "
        "Owen Castle kept the copy and Hannah Pryce logged it."
    )
    assert _detect(text, Category.PERSON) == [
        "Nathan Brook", "Lucy Farrow", "Owen Castle", "Hannah Pryce",
    ]


def test_korean_names_standing_alone_in_lists_and_cells():
    text = (
        "참석: 표서준, 어진솔; 육하람\n"
        "발신 | 사공유나\n"
        "수신 | 마예린\n"
    )
    assert _detect(text, Category.PERSON) == [
        "표서준", "어진솔", "육하람", "사공유나", "마예린",
    ]


def test_korean_document_nouns_in_lists_are_not_names():
    text = "첨부: 지원서, 고지서; 안내문\n구분 | 임원진\n비고 | 주민\n제출: 신청서, 계약서\n"
    assert _detect(text, Category.PERSON) == []


def test_korean_name_embedded_in_english_sentence():
    text = (
        "The board appoints 표서준 as secretary. 육하람 approves the minutes.\n"
        "The seal of 사공유나 was checked against the register."
    )
    assert _detect(text, Category.PERSON) == ["표서준", "육하람", "사공유나"]


def test_korean_common_noun_in_english_sentence_is_not_a_name():
    text = "The term 우선주 means preferred shares and 조정안 means the proposal."
    assert _detect(text, Category.PERSON) == []


def test_korean_names_in_person_specific_prose_contexts():
    text = (
        "회사는 표서준에게 원본을 송부한다.\n"
        "이사회는 감사인으로 육하람을 지명한다.\n"
        "문서에는 마예린의 서명이 있다."
    )
    assert _detect(text, Category.PERSON) == ["표서준", "육하람", "마예린"]


def test_korean_nouns_in_the_same_contexts_are_not_names():
    text = (
        "회사는 주주에게 배당금을 지급한다.\n"
        "이사회는 대리인으로 변호사를 지명한다.\n"
        "문서에는 당사자의 서명이 있다."
    )
    assert _detect(text, Category.PERSON) == []


def test_standalone_korean_names_may_end_in_particle_like_syllables():
    text = "서명: 표가은, 육지인; 마하늘\n"
    assert _detect(text, Category.PERSON) == ["표가은", "육지인", "마하늘"]


def test_name_before_a_field_label_on_the_next_line_is_kept():
    text = (
        "Reviewer: Rowan Pryce\nSupplier: Heron Vale Holdings\n"
        "Contact: Declan Farrow\nWitness: Tessa Quill\nRecords agent: none\n"
    )
    assert _detect(text, Category.PERSON) == ["Rowan Pryce", "Declan Farrow", "Tessa Quill"]


def test_korean_names_in_delivery_agency_and_instruction_prose():
    text = (
        "원본은 표서준 앞으로 송부하고 사본은 육하람 앞으로 보관한다.\n"
        "자료는 마예린을 통하여 접수했다.\n"
        "회사는 변지후를 감사인으로 선임한다.\n"
        "도윤재는 한빛상사 주식회사를 대신하여 날인했다.\n"
        "추나연이 한빛상사 주식회사의 지시에 따라 보관했다.\n"
        "사본은 탁민준이 기하윤에게 넘겼다.\n"
        "명부에는 편수아 및 석재민의 이름을 적었다."
    )
    assert sorted(_detect(text, Category.PERSON)) == sorted([
        "표서준", "육하람", "마예린", "변지후", "도윤재", "추나연",
        "탁민준", "기하윤", "편수아", "석재민",
    ])


def test_korean_nouns_in_delivery_agency_and_instruction_prose_are_not_names():
    text = (
        "원본은 본사 앞으로 송부한다.\n"
        "자료는 대리인을 통하여 접수했다.\n"
        "이사회는 대리인을 감사인으로 선임한다.\n"
        "대표이사는 회사를 대신하여 날인했다.\n"
        "담당자가 회사의 지시에 따라 보관했다.\n"
        "사본은 담당자가 주주에게 넘겼다.\n"
        "명부에는 주주 및 임원의 이름을 적었다."
    )
    assert _detect(text, Category.PERSON) == []


def test_everyday_word_first_names_need_person_context():
    text = (
        "Reviewer: Hunter Vale\nSupplier: Orrin Trading LLC\n"
        "Counsel Austin Pell reviewed the draft.\n"
        "Chase Morrow signed for the buyer.\n"
    )
    assert _detect(text, Category.PERSON) == ["Hunter Vale", "Austin Pell", "Chase Morrow"]


def test_everyday_word_first_names_without_person_context_are_not_names():
    text = "Reviewer: Annual Review\nThe route covers 40 Miles North.\nWitness: Jordan Valley\n"
    assert _detect(text, Category.PERSON) == []


def test_standalone_korean_names_on_windows_line_endings():
    text = "발신 | 표서준\r\n수신 | 육하람\r\n명부\r\n마예린, 변지후\r\n"
    assert _detect(text, Category.PERSON) == ["표서준", "육하람", "마예린", "변지후"]


def test_context_first_name_listed_beside_a_person():
    text = (
        "Holders: Hunter Vale / Martin Reed\n"
        "보관인: 표서준 | Austin Pell\n"
        "The file bears Robin Wood beside Chase Morrow.\n"
    )
    assert sorted(_detect(text, Category.PERSON)) == sorted(
        ["Hunter Vale", "Martin Reed", "표서준", "Austin Pell", "Robin Wood", "Chase Morrow"]
    )


def test_bank_or_group_listed_beside_a_person_is_not_a_person():
    text = "Payees: Martin Reed, Chase Bank\nParties: Martin Reed, Hunter Group\n"
    assert _detect(text, Category.PERSON) == ["Martin Reed", "Martin Reed"]


def test_ner_organization_with_a_named_persons_exact_text_is_that_person():
    from redactor.detection.engine import retype_named_people
    from redactor.models import Source, TextSpan

    def span(text, start, category, source):
        return TextSpan(start=start, end=start + len(text), text=text, category=category,
                        confidence=0.8, sources=[source])

    spans = [
        span("Rowan Pryce", 0, Category.PERSON, Source.REGEX),
        span("Rowan Pryce", 40, Category.ORG, Source.NER),
        span("Pryce Holdings", 60, Category.ORG, Source.NER),
        span("Heron Vale", 80, Category.ORG, Source.NER),
    ]
    assert [s.category for s in retype_named_people(spans)] == [
        Category.PERSON, Category.PERSON, Category.ORG, Category.ORG,
    ]


def test_ner_organization_ends_before_the_next_lines_field_label():
    from redactor.detection.engine import _ner_org_before_field_label
    from redactor.models import Source, TextSpan

    def org(text, surface):
        start = text.index(surface)
        return _ner_org_before_field_label(text, TextSpan(
            start=start, end=start + len(surface), text=surface,
            category=Category.ORG, confidence=0.8, sources=[Source.NER])).text

    assert org("Holders: Rowan Pryce\r\nOrganisation: Heron Ltd", "Rowan Pryce\r\nOrganisation") == "Rowan Pryce"
    assert org("Origin | Rowan Pryce\nDestination | Heron", "Rowan Pryce\nDestination") == "Rowan Pryce"
    assert org("Theodore Vossberg\nConsulting LLC", "Theodore Vossberg\nConsulting") == "Theodore Vossberg\nConsulting"


def test_korean_suffix_company_before_period_or_locative_particle():
    text = (
        "The sender is 한빛상사 주식회사.\n"
        "서류를 다온물산 주식회사에 제출했다.\n"
        "대금은 누리테크 주식회사로 지급한다.\n"
    )
    assert _detect(text, Category.ORG) == ["한빛상사 주식회사", "다온물산 주식회사", "누리테크 주식회사"]


def test_korean_role_label_after_a_role_label_is_a_heading():
    text = "계약당사자 대리인\n한빛상사 주식회사 — 표서준\n입회인 증인\n"
    assert _detect(text, Category.PERSON) == ["표서준"]


def test_korean_name_before_possessive_document_noun():
    text = "표서준의 자료를 접수했다.\n육하람의 확인서와 마예린의 증명서를 제출했다.\n"
    assert _detect(text, Category.PERSON) == ["표서준", "육하람", "마예린"]


def test_korean_noun_before_possessive_document_noun_is_not_a_name():
    text = "회사의 자료를 접수했다.\n주주의 확인서와 감사인의 증명서를 제출했다.\n"
    assert _detect(text, Category.PERSON) == []


def test_postal_code_is_never_cut_inside_a_longer_number():
    text = "located at 42 Harbor Road, Unit 02-15, Singapore 489321 (the Consultant)."
    assert _detect(text, Category.ADDRESS) == ["42 Harbor Road, Unit 02-15, Singapore 489321"]


def test_us_city_line_below_the_street_line_is_part_of_the_address():
    text = (
        "Heron Vale LLC\n\n4410 W. Elm Creek Parkway North, Suite 210\n\nTulsa, Oklahoma 74103\n\n"
        "Attention: Legal\n\t  \t    77 Quarry Street\n\n\t  \t    Fresno, CA 93721\n"
    )
    assert _detect(text, Category.ADDRESS) == [
        "4410 W. Elm Creek Parkway North, Suite 210\n\nTulsa, Oklahoma 74103",
        "77 Quarry Street\n\n\t  \t    Fresno, CA 93721",
    ]


def test_street_without_type_word_is_anchored_by_its_city_line():
    text = "Notices to Consultant:\n\nRowan Pryce\n\n518 Larkmoor\n\nDenver, Colorado  80203\n"
    assert _detect(text, Category.ADDRESS) == ["518 Larkmoor\n\nDenver, Colorado  80203"]


def test_year_heading_above_a_city_line_is_not_a_street():
    assert _detect("The 2026 Amendment\nDenver, Colorado 80203\n", Category.ADDRESS) == []


def test_korean_prose_after_a_role_label_without_colon_is_not_a_name():
    text = (
        "계약당사자 상호간의 권리와 의무를 정한다.\n"
        "당사자 일방이 파산한 경우 해지할 수 있다.\n"
        "입회인 표서준이 확인했다.\n"
        "당사자: 육하람\n"
    )
    assert _detect(text, Category.PERSON) == ["표서준", "육하람"]


def test_amount_and_date_table_cells_are_not_a_phone_number():
    text = "선 급 금\n\n\t\n\n\\25,000,000\n\n\t\n\n2024.03.15\n\n\t\n\n현금\n"
    assert _detect(text, Category.PHONE) == []


def test_phone_numbers_still_found_after_the_blank_line_rule():
    text = "Phone: (212) 555-0147; Fax: 212-555-0198\n전화 02-3456-7890\n"
    assert _detect(text, Category.PHONE) == ["(212) 555-0147", "212-555-0198", "02-3456-7890"]


def test_abbreviated_street_type_with_period_keeps_its_city_line():
    text = "If to the Consultant:\nRowan Pryce\n88 Alder Pines Blvd.\nCoral Gables, FL 33146\n"
    assert _detect(text, Category.ADDRESS) == ["88 Alder Pines Blvd.\nCoral Gables, FL 33146"]


def test_level_is_a_unit_in_an_office_address():
    text = "with its office located at 12 Marlow Road, Level 4, Orchard Point, Singapore 238870 (the Company)"
    assert _detect(text, Category.ADDRESS) == ["12 Marlow Road, Level 4, Orchard Point, Singapore 238870"]


def test_street_line_ending_a_sentence_does_not_take_the_period():
    assert _detect("Deliver to 77 Quarry Street. Then call.", Category.ADDRESS) == ["77 Quarry Street"]


def test_spaced_hangul_noun_phrase_is_not_a_person_candidate():
    from redactor.detection.korean import is_korean_entity_candidate

    assert not is_korean_entity_candidate("성과배분 산정방법", Category.PERSON)
    assert not is_korean_entity_candidate("계약해지 손해배상", Category.PERSON)
    assert is_korean_entity_candidate("알렉산더 모건", Category.PERSON)


def test_unit_without_comma_and_city_line_without_comma():
    text = (
        "Heron Ltd\n12 W Alder St Suite 300\nDayton, Ohio 45402\nAttention: CEO\n"
        "Rowan Pryce\n\n610 Birch Hollow Lane Unit 2C\n\nAllentown PA 18101\n"
        "C/O Office\n\n44 Quarry Oaks Circle – Suite 210\n\nRaleigh NC 27601\n"
        "Address: 7 Marina Boulevard #21-05, Harbour Point, Singapore 018989; Telephone\n"
    )
    assert _detect(text, Category.ADDRESS) == [
        "12 W Alder St Suite 300\nDayton, Ohio 45402",
        "610 Birch Hollow Lane Unit 2C\n\nAllentown PA 18101",
        "44 Quarry Oaks Circle – Suite 210\n\nRaleigh NC 27601",
        "7 Marina Boulevard #21-05, Harbour Point, Singapore 018989",
    ]


def test_typeless_street_with_suite_is_anchored_by_its_city_line():
    text = "Heron Ltd\n\n7710 Camino Real, Suite 410\n\nFresno, CA 93721\n\nAttention: CEO\n"
    assert _detect(text, Category.ADDRESS) == ["7710 Camino Real, Suite 410\n\nFresno, CA 93721"]


def test_dictionary_words_after_a_name_cue_are_a_form_heading():
    text = "Print Name\t \tSocial Security Number\nBy: Nam Jae Woo\n"
    assert _detect(text, Category.PERSON) == ["Nam Jae Woo"]


def test_roman_numeral_list_item_is_not_a_case_caption():
    text = "iv. The orders are all Final.\nv. No party shall pay costs.\nHolloway v. Brightmere Capital LLC\n"
    people = _detect(text, Category.PERSON)
    assert "Final." not in people and "No" not in people


def test_company_defined_short_name_is_the_company_not_a_person():
    text = (
        "Marlow Pryce & Associates, Inc. (\"Marlow Pryce\") and the Office of Fair Trading (the \"OFT\") agree. "
        "Marlow Pryce shall pay. The OFT may audit Marlow Pryce."
    )
    assert _detect(text, Category.PERSON) == []


def test_street_and_parish_names_are_not_people():
    from redactor.detection.engine import drop_place_people
    from redactor.models import Source, TextSpan

    def person(surface, source):
        return TextSpan(start=0, end=len(surface), text=surface, category=Category.PERSON,
                        confidence=0.8, sources=[source])

    kept = drop_place_people([person("Orchard Way", Source.NER), person("Saint Ives Parish", Source.NER),
                              person("Rowan Way", Source.REGEX), person("Rowan Pryce", Source.NER)])
    assert [s.text for s in kept] == ["Rowan Way", "Rowan Pryce"]


def test_signature_row_with_two_names_is_two_people():
    text = (
        "By:\t/s/ Rowan Pryce\t \tDeclan Farrow\nName:\tRowan Pryce\t \tDeclan Farrow\n"
        "Attn: Tessa Quill\nTelecopy No: 973-555-0100\n"
    )
    people = _detect(text, Category.PERSON)
    assert all("\t" not in p and "\n" not in p for p in people)
    assert {"Rowan Pryce", "Declan Farrow", "Tessa Quill"} <= set(people)


def test_names_joined_by_ampersand_are_a_firm():
    from redactor.detection.engine import retype_named_people
    from redactor.models import Source, TextSpan

    span = TextSpan(start=0, end=24, text="Rowan Pryce & Associates", category=Category.PERSON,
                    confidence=0.8, sources=[Source.NER])
    assert retype_named_people([span])[0].category is Category.ORG


def test_topic_marked_noun_before_a_title_is_not_a_name():
    text = "회사는 변호사를 감사인으로 선임한다.\n본사는 회계사 사무실에 있다.\n표서준 변호사가 검토했다.\n"
    assert _detect(text, Category.PERSON) == ["표서준"]


def test_cue_before_a_place_or_building_is_not_a_name():
    assert _detect("Contact: Mason Street Office\nContact: Rose Garden Hotel\n", Category.PERSON) == []


def test_model_proposals_that_restate_defined_terms_are_noise():
    from redactor.detection.gliner import _defined_term_noise, _defined_term_words

    text = 'Heron Ltd (the "Company") and Rowan Pryce (the "Consultant"); each "Group Company"; a "Company Indemnitee".'
    defined = _defined_term_words(text)
    for surface in ["Company and Consultant", "Company Indemnitee", "Company or a Group Company",
                    "Group Companies", "corporation or other entity", "ㅇㅇㅇ", "디자인 수요자"]:
        assert _defined_term_noise(surface, defined), surface
    for surface in ["Rowan Pryce", "Heron Ltd", "알렉산더 모건", "남궁 민수"]:
        assert not _defined_term_noise(surface, defined), surface


def test_korean_defined_figure_is_not_a_person_alias():
    text = '검사의 방법 및 시기, 대금(이하 "하도급대금"이라 한다)을 정한다. 하도급대금은 매월 지급한다.\n'
    assert _detect(text, Category.PERSON) == []


def test_four_syllable_korean_noun_is_not_a_name():
    from redactor.detection.korean import is_korean_entity_candidate

    for noun in ("지체일수", "기성부분", "조정요건"):
        assert not is_korean_entity_candidate(noun, Category.PERSON), noun
    assert is_korean_entity_candidate("남궁민수", Category.PERSON)
    assert is_korean_entity_candidate("제갈도현", Category.PERSON)


def test_korean_form_labels_and_checkbox_marks_are_not_names():
    text = (
        "※ 개인사업자의\n\t경우 대표자 인감\n상호명 대표자명\n"
        "※ 신청내용에 O or V 표시해 주십시오\n"
        "대표자\n\t: \n\n\t\n\n\t계약 상대자\n"
        "대표자: 표서준\n"
    )
    assert _detect(text, Category.PERSON) == ["표서준"]


def test_numbered_highway_is_a_street_but_a_reporter_citation_is_not():
    text = (
        "The office is at 3101 S. US-1, Ft. Pierce, Florida 34982 (the \"Office\").\n"
        "Ship to 1200 State Road 7, Margate, FL 33063.\n"
        "See Roe v. Wade, 410 U.S. 113 (1973). Section 12 Highway 5 rules apply.\n"
    )
    assert _detect(text, Category.ADDRESS) == [
        "3101 S. US-1, Ft. Pierce, Florida 34982",
        "1200 State Road 7, Margate, FL 33063",
    ]


def test_city_line_after_a_page_number_belongs_to_the_street():
    text = "Notices go to 520 Carpenter Lane\n\n12\n\nPhiladelphia, PA 19119, Attention: Board."
    assert _detect(text, Category.ADDRESS) == ["520 Carpenter Lane\n\n12\n\nPhiladelphia, PA 19119"]


def test_hong_kong_address_keeps_flat_block_and_building():
    text = (
        "Address: Unit 1407, Block C, Harbour Crest Estate, 9 Kingfisher Road, North Point, Hong Kong; Fax: none.\n"
        "Office: 18/F, Yuen Shun Industrial Building, 16 Yuen Shun Circuit, Shatin, New Territories, Hong Kong.\n"
    )
    assert _detect(text, Category.ADDRESS) == [
        "Unit 1407, Block C, Harbour Crest Estate, 9 Kingfisher Road, North Point, Hong Kong",
        "18/F, Yuen Shun Industrial Building, 16 Yuen Shun Circuit, Shatin, New Territories, Hong Kong",
    ]
    assert _detect(text, Category.PERSON) == []


def test_side_by_side_addresses_are_read_per_column():
    text = (
        "If to the Company:\t\tIf to the Consultant:\n"
        "111 Somerset Road,\t\t88 Kemuning Road,\n"
        "Level 3, TripleOne Somerset\t\tUnit 05-12,\n"
        "Singapore 238164\t\tSingapore 679999\n"
        "Attention: Rowan Pryce\t\tAttention: Declan Farrow\n"
    )
    addresses = _detect(text, Category.ADDRESS)
    assert all("\t" not in a for a in addresses)
    assert set(addresses) == {"111 Somerset Road", "Level 3, TripleOne Somerset", "Singapore 238164",
                              "88 Kemuning Road", "Unit 05-12", "Singapore 679999"}
    assert sorted(_detect(text, Category.PERSON)) == ["Declan Farrow", "Rowan Pryce"]


def test_citation_abbreviation_and_role_nouns_are_not_people():
    from redactor.detection.engine import drop_role_noun_people
    from redactor.models import Source, TextSpan

    text = (
        "as defined under Treas. Reg. §1.409A-3. The Securityholder and its assigns (the "
        "“Securityholder Releasors”) release claims. Each Securityholder Releasor agrees. "
        "Rowan Pryce signs for the Securityholder."
    )

    def person(surface, source=Source.NER):
        start = text.index(surface)
        return TextSpan(start=start, end=start + len(surface), text=surface, category=Category.PERSON,
                        confidence=0.8, sources=[source])

    kept = drop_role_noun_people(text, [person("Treas"), person("Securityholder"),
                                        person("Securityholder Releasor"), person("Rowan Pryce"),
                                        person("Securityholder", Source.REGEX)])
    assert [(s.text, s.sources) for s in kept] == [("Rowan Pryce", [Source.NER]),
                                                   ("Securityholder", [Source.REGEX])]


def test_model_person_naming_an_office_is_dropped():
    from redactor.detection.gliner import _OFFICE_OF_RE

    for surface in ("Chairman of the SIAC", "President of the Court", "the Secretary of State"):
        assert _OFFICE_OF_RE.match(surface), surface
    for surface in ("Rowan Pryce", "Chairman Rowan Pryce"):
        assert not _OFFICE_OF_RE.match(surface), surface


def test_glossary_pair_is_not_two_people_but_a_transliterated_name_is():
    from redactor.detection.engine import HybridDetector
    from redactor.detection.korean import KoreanDetector

    text = (
        "1.4. 변경 명령(Change Order)이란 계약의 변경이다. 공급자(Third Party Vendor)를 둔다. "
        "Affiliates (수탁자)는 제외한다. 합리적인 노력(Commercially Reasonable Efforts)을 다한다.\n"
        "그러나 시네오스 헬스(Syneos Health)는 책임지지 않는다. "
        "This is between Heron and Rowan Pryce (로완 프라이스).\n"
    )
    people = {s.text for s in HybridDetector([KoreanDetector()]).detect(text) if s.category is Category.PERSON}
    assert people == {"시네오스 헬스", "Syneos Health", "Rowan Pryce", "로완 프라이스"}


def test_hangul_and_latin_sound_checks():
    from redactor.detection.korean import _sounds_alike

    for hangul, latin in [("서머 하우스", "summer house"), ("알렉산더 모건", "Alexander Morgan"),
                          ("시네오스 헬스", "Syneos Health"), ("남궁민수", "nam kung min su")]:
        assert _sounds_alike(hangul, latin), (hangul, latin)
    for hangul, latin in [("변경 명령", "Change Order"), ("작업 명령서", "Work Order"),
                          ("수탁자", "Affiliates"), ("합리적인 노력", "Commercially Reasonable Efforts")]:
        assert not _sounds_alike(hangul, latin), (hangul, latin)


def test_korean_contract_prose_is_not_a_person():
    text = (
        "1.2. “계약”이라 함은 본 기본 계약과 당사자 간에 체결되는 모든 수정 사항을 의미한다.\n"
        "어떠한 조항도 파트너십, 원리인/대리인, 고용주/직원 관계를 구성하지 않는다.\n"
        "채권자 권리의 일반적인 제한을 제외한다. 증인 인터뷰 및 증언에 드는 비용을 부담한다.\n"
        "손해 및 수수료(반드시 합리적인 변호사 수수료를 포함하여)를 배상한다.\n"
        "4. 각 당사자의 대표, 보증 및 의무. 자신의 선택에 따라 변호사를 고용한다.\n"
        "보상받는 당사자가 변호사와 함께 변호하며, 별도의 변호사 비용을 부담한다.\n"
        "증인 홍길동의 진술에 따르면 양도인 어진솔도 동의하였다. 표서준 변호사가 검토했다.\n"
        "증인 김지은은 진술했고 보증인 박영수만 서명했다. 이선택 변호사가 입회했다.\n"
    )
    assert _detect(text, Category.PERSON) == ["홍길동", "어진솔", "표서준", "김지은", "박영수", "이선택"]


def test_statute_and_stray_bracket_are_not_part_of_a_person():
    text = (
        "Under the Federal Food, Drug, and Cosmetic Act and the Medicare Act, Rowan Pryce acts.\n"
        "또한, 신요스 헬스( Syneos Health)는 공개할 수 있다.\n"
    )
    people = _detect(text, Category.PERSON)
    assert "Rowan Pryce" in people and "Syneos Health" in people
    assert not any(p.endswith(("Act", ")")) for p in people)


@pytest.mark.parametrize("mark", ["™", "T"])  # the engine sees folded text, where ™ is "T"
def test_group_company_defined_by_its_short_name_is_an_organization(mark):
    # Public SEC Exhibit 10.51 preamble (tests/corpus/regression). There the
    # name inside "a Syneos Health™ group company" had been propagated as a
    # person from "signed by Syneos Health", so the nearest span before the
    # definition was that person and the alias rule kept it a person.
    from redactor.detection.engine import retype_organization_aliases
    from redactor.models import Source, TextSpan

    text = (
        "made by and between inVentiv Commercial Services, LLC, a New Jersey limited liability "
        f"company and a Syneos Health{mark} group company, with an office located at 500 Atrium Drive, "
        "Somerset, NJ 08873 (“ Syneos Health ”) and VBI Vaccines Inc.\n"
        "No Work Order binds unless signed by Syneos Health or by Rowan Pryce (“ Pryce ”).\n"
        "Syneos shall perform the Services.\n"
    )

    def span(surface, category, nth=0, source=Source.PROPAGATION):
        start = [m.start() for m in re.finditer(re.escape(surface), text)][nth]
        return TextSpan(start=start, end=start + len(surface), text=surface, category=category,
                        confidence=0.8, sources=[source])

    spans = [
        span("inVentiv Commercial Services, LLC", Category.ORG, source=Source.REGEX),
        span("Syneos Health", Category.PERSON, 0),
        span("500 Atrium Drive, Somerset, NJ 08873", Category.ADDRESS, source=Source.REGEX),
        span("Syneos Health", Category.PERSON, 2, source=Source.REGEX),
        span("Syneos", Category.PERSON, 3, source=Source.NER),
        span("Rowan Pryce", Category.PERSON, source=Source.REGEX),
        span("Pryce", Category.PERSON, 1, source=Source.PROPAGATION),
    ]
    out = retype_organization_aliases(text, spans)
    assert [s.category for s in out if "Syneos" in s.text] == [Category.ORG] * 3
    assert [s.category for s in out if "Pryce" in s.text] == [Category.PERSON] * 2


def test_common_noun_with_a_particle_is_not_a_spaced_person():
    text = (
        "수신 당사자는 전자 데이터의 정상적인 백업 절차로 인해 백업 서버나 다른 원천에 "
        "저장된 전자 형태로 보관한 경우에만 비밀 정보의 복사본을 보유할 수 있다.\n"
        "담당자 마이클 존슨이 연락한다.\n"
    )
    from redactor.detection.korean_ner import KoreanNerDetector

    model = KoreanNerDetector(Settings().korean_spacy_model)
    people = [s.text for s in model.detect(text) if s.category is Category.PERSON]
    assert "마이클 존슨" in people, people
    assert not any("서버" in p or "백업" in p for p in people), people
    assert not any("서버" in p or "백업" in p for p in _detect(text, Category.PERSON))


def test_korean_rendering_of_a_company_and_an_acronym_gloss_are_not_people():
    # Public SEC Exhibit 10.51 (tests/corpus/regression), Korean rows.
    text = (
        "made by and between inVentiv Commercial Services, LLC, a New Jersey limited liability "
        "company and a Syneos Health™ group company, with an office located at 500 Atrium Drive, "
        "Somerset, NJ 08873 (“ Syneos Health ”) and VBI Vaccines Inc. (“ Client ”).\n"
        "WHEREAS, 블루노트 헬스(Syneos Health)는 약품 분야의 고객에게 서비스를 제공한다.\n"
        "그러나 시네오스 헬스(Syneos Health)와 고객은 합의한다. 시네오스 헬스는 보고한다.\n"
        "규제 당국은 FDA, 유럽 의약품 기구 (EMA) 또는 유럽 경제 지역(EEA) 내 기관을 말한다.\n"
        "증인 홍길동(Hong Gildong)이 서명했다.\n"
        "SYNEOS HEALTH\nBy: Rowan Pryce\n"
    )
    engine = build_engine("deterministic", Settings(gliner_enabled=False, presidio_enabled=False))
    spans = engine.detect(text)
    people = {s.text for s in spans if s.category is Category.PERSON}
    orgs = {s.text for s in spans if s.category is Category.ORG}
    for phrase in ("블루노트 헬스", "시네오스 헬스", "유럽 의약품 기구", "유럽 경제 지역", "Syneos Health",
                   "SYNEOS HEALTH"):
        assert phrase not in people, people
    assert {"블루노트 헬스", "시네오스 헬스", "유럽 의약품 기구", "EMA"} <= orgs, orgs
    assert {"홍길동", "Hong Gildong"} <= people, people


def test_region_glossed_with_an_acronym_is_a_jurisdiction():
    text = "서비스가 유럽 경제 지역(EEA) 내에서 처리되면 유럽 의약품 기구 (EMA)에 보고한다.\n"
    engine = build_engine("deterministic", Settings(gliner_enabled=False, presidio_enabled=False))
    kinds = {s.text: s.category for s in engine.detect(text)}
    assert kinds.get("유럽 경제 지역") is Category.JURISDICTION, kinds
    assert kinds.get("EEA") is Category.JURISDICTION, kinds
    assert kinds.get("유럽 의약품 기구") is Category.ORG, kinds


def test_model_org_that_is_a_jurisdiction_elsewhere_takes_that_type():
    text = (
        "If the Services include processing of personal data within the European Economic Area "
        "(EEA), the Parties agree to the terms.\n"
        "서비스가 유럽 경제 지역(EEA) 내에서 개인정보의 처리를 포함한다면 당사자들은 합의한다.\n"
    )
    engine = build_engine("deterministic", Settings(gliner_enabled=False, presidio_enabled=False))
    eea = [s.category for s in engine.detect(text) if s.text == "EEA"]
    assert eea == [Category.JURISDICTION, Category.JURISDICTION], eea
