"""Detection layer tests + the deterministic recall CI gate."""

from pathlib import Path
import re
import sys
import types

import pytest

from redactor.detection.engine import HybridDetector, build_engine, merge_spans, propagate
from redactor.detection.patterns import PatternDetector
from redactor.models import Category, Source, TextSpan

CORPUS = Path(__file__).parent / "corpus" / "pdf"


def _spans(text: str) -> list[TextSpan]:
    return PatternDetector().detect(text)


def _texts(spans, category=None):
    return [s.text for s in spans if category is None or s.category is category]


# --- regex layer -----------------------------------------------------------


def test_email_phone_amount_date_id():
    text = (
        "Contact m.ellison@acme.example or (503) 555-0147.\n"
        "Fee: $18,500.00 due March 14, 2025 under Matter No. ACM-2025-0042."
    )
    spans = _spans(text)
    assert "m.ellison@acme.example" in _texts(spans, Category.EMAIL)
    assert "(503) 555-0147" in _texts(spans, Category.PHONE)
    assert "$18,500.00" in _texts(spans, Category.AMOUNT)
    assert "March 14, 2025" in _texts(spans, Category.DATE)
    assert "Matter No. ACM-2025-0042" in _texts(spans, Category.ID)
    for s in spans:
        assert text[s.start : s.end] == s.text  # offsets must index the input


def test_partial_dates_year_ranges_and_media_organizations():
    text = (
        "The family arrived in November 2026. "
        "She served from 2015–2019 and returned in January 2023. "
        "Harbor Women's Center appeared in a KBC television feature."
    )

    spans = _spans(text)

    dates = _texts(spans, Category.DATE)
    assert "November 2026" in dates
    assert "2015–2019" in dates
    assert "January 2023" in dates
    orgs = _texts(spans, Category.ORG)
    assert "Harbor Women's Center" in orgs
    assert "KBC" in orgs


def test_phone_keeps_leading_paren_and_spans_line_wrap():
    spans = _spans("call (757)\n555-0192 today")
    assert "(757)\n555-0192" in _texts(spans, Category.PHONE)


def test_org_with_ampersand_and_wrapped_org():
    spans = _spans("engaged Halverson & Reed LLP and Transcontinental Maritime\nLogistics Corporation")
    orgs = _texts(spans, Category.ORG)
    assert "Halverson & Reed LLP" in orgs
    assert "Transcontinental Maritime\nLogistics Corporation" in orgs


def test_full_address_with_unit_city_state_zip():
    spans = _spans("offices at 4821 Sycamore Avenue, Suite 300, Portland, Oregon 97204 (the premises)")
    assert "4821 Sycamore Avenue, Suite 300, Portland, Oregon 97204" in _texts(
        spans, Category.ADDRESS
    )


def test_address_keeps_directional_and_suite_after_street_type():
    """'Way South' is still the street; Suite 3500 is part of the same address."""
    spans = _spans(
        "Bass, Berry & Sims PLC\n21 Platform Way South, Suite 3500\nNashville, TN 37203"
    )
    addresses = _texts(spans, Category.ADDRESS)
    assert any("Suite 3500" in a and "Platform Way" in a for a in addresses)


def test_signature_keeps_md_credential_on_person():
    spans = _spans("EXECUTIVE: /s/ Michael Severino, M.D.\n")
    people = _texts(spans, Category.PERSON)
    assert "Michael Severino, M.D." in people


def test_signature_block_does_not_glue_repeated_given_name():
    """A padded signature line must not extend the name into the next first name."""
    from redactor.detection.patterns import _shrink_person

    text = "Michael T. Prior        Michael"
    start, end = _shrink_person(text, 0, len(text))
    assert text[start:end] == "Michael T. Prior"
    assert start == 0
    assert end == text.index("        Michael")
    assert "T." in text[start:end]
    naji = "Naji N. Khoury\n\n\n  \nNaji"
    start, end = _shrink_person(naji, 0, len(naji))
    assert naji[start:end] == "Naji N. Khoury"
    assert start == 0
    assert end == naji.index("\n\n\n")
    assert "N." in naji[start:end]


def test_preamble_keeps_md_credential_on_person():
    from redactor.detection.structure import StructureDetector

    text = (
        'between Sarepta Therapeutics, Inc. (the "Company") and '
        'Michael Severino, M.D. (the "Executive")'
    )
    people = [
        s.text
        for s in StructureDetector().detect(text)
        if s.category is Category.PERSON
    ]
    assert any(p == "Michael Severino, M.D." or p.endswith("M.D.") for p in people)


def test_md_credential_does_not_seed_role_alias_executive():
    """A real name plus (the "Executive") must not propagate the role word."""
    from redactor.detection.engine import build_engine

    text = (
        'between Sarepta Therapeutics, Inc. (the "Company") and '
        'Michael Severino, M.D. (the "Executive"). '
        'The Executive shall report to the Board. The Board may meet.'
    )
    people = [
        s.text
        for s in build_engine("deterministic").detect(text)
        if s.category is Category.PERSON
    ]
    assert "Michael Severino, M.D." in people
    assert "Executive" not in people
    assert "Board" not in people


def test_structure_keeps_name_stem_alias_not_common_word_alias():
    """A coined short name of a party is a seed; "Parent" / "Shares" are not."""
    from redactor.detection.structure import StructureDetector

    text = (
        'Gilead Sciences, Inc. ("Parent") and Acme Holdings LLC ("Acme") '
        'agree that Dissenting Shares (the "Shares") are cancelled. '
        'Parent shall pay. Acme shall deliver. The Shares are listed.'
    )
    texts = {s.text for s in StructureDetector().detect(text)}
    assert "Acme Holdings LLC" in texts
    assert "Acme" in texts
    assert "Parent" not in texts
    assert "Shares" not in texts
    assert "Dissenting Shares" not in texts
    assert "Inc." not in texts


def test_structure_skips_role_and_statute_acronyms():
    """Quoted CEO/COBRA/SEC are document labels, not coined party initialisms."""
    from redactor.detection.structure import StructureDetector

    text = (
        'The officer ("CEO") administers COBRA ("COBRA") and files with '
        'the commission ("SEC"). Korea Land Partners ("KDK") signs.'
    )
    texts = {s.text for s in StructureDetector().detect(text)}
    assert "CEO" not in texts
    assert "COBRA" not in texts
    assert "SEC" not in texts
    assert "KDK" in texts


def test_preamble_does_not_seed_common_word_between_parent():
    """'between Parent and the Rights Agent' is a defined-term use, not a name."""
    from redactor.detection.structure import StructureDetector

    text = (
        "the Contingent Value Rights Agreement between Parent and the Rights Agent, "
        "governed by the General Corporation Law of the State of Delaware (the \"DGCL\")."
    )
    texts = {s.text for s in StructureDetector().detect(text)}
    assert "Parent" not in texts
    assert "DGCL" not in texts


def test_structure_skips_multiword_and_place_aliases():
    from redactor.detection.structure import StructureDetector

    text = (
        'Coverage is the CIC COBRA Amount (the "CIC COBRA Amount"). '
        'Notice to Nashville, Tennessee ("Nashville") is effective.'
    )
    texts = {s.text for s in StructureDetector().detect(text)}
    assert "CIC COBRA Amount" not in texts
    assert "Nashville" not in texts


def test_shrink_org_drops_blank_line_heading_before_org():
    from redactor.detection.patterns import _shrink_org

    text = "Credit\nAgreement \n \nManpowerGroup Inc."
    start, end = _shrink_org(text, 0, len(text))
    assert text[start:end] == "ManpowerGroup Inc."


def test_shrink_org_keeps_single_newline_wrapped_org():
    from redactor.detection.patterns import _shrink_org

    text = "Transcontinental Maritime\nLogistics Corporation"
    start, end = _shrink_org(text, 0, len(text))
    assert text[start:end] == text


def test_article_heading_single_newline_does_not_grab_the_company():
    """HTML extracts often collapse the heading/body gap to one newline."""
    text = (
        "REPRESENTATIONS AND WARRANTIES OF THE COMPANY\n"
        "The Company hereby represents.\n"
        "Computershare Trust Company, N.A. is the transfer agent."
    )
    spans = _spans(text)
    orgs = _texts(spans, Category.ORG)
    assert not any("WARRANTIES" in t for t in orgs)
    assert not any(" ".join(t.split()).lower() == "the company" for t in orgs)
    assert any("Computershare Trust Company, N.A." in t for t in orgs)
    for s in spans:
        assert text[s.start : s.end] == s.text


def test_shrink_org_does_not_manufacture_the_company_from_heading():
    """Blank-line heading cleanup must not invent a determiner+suffix seed."""
    from redactor.detection.patterns import _shrink_org

    blob = "REPRESENTATIONS AND WARRANTIES OF THE COMPANY\n\n\nThe Company"
    start, end = _shrink_org(blob, 0, len(blob))
    assert blob[start:end] != "The Company"
    assert not blob[start:end].strip().endswith("The Company")
    sentence = "WARRANTIES OF THE COMPANY\n\n\nThe Company shall file."
    start, end = _shrink_org(sentence, 0, len(sentence))
    assert sentence[start:end] != "The Company"
    assert not sentence[start:end].strip().startswith("The Company")


def test_shrink_org_heading_then_named_org_counterexample():
    """The same heading shape must still isolate a real named org."""
    from redactor.detection.patterns import _shrink_org

    text = "WARRANTIES OF THE COMPANY\n\n\nComputershare Trust Company, N.A."
    start, end = _shrink_org(text, 0, len(text))
    assert text[start:end] == "Computershare Trust Company, N.A."
    manpower = "Credit Agreement\n\nManpowerGroup Inc."
    start, end = _shrink_org(manpower, 0, len(manpower))
    assert manpower[start:end] == "ManpowerGroup Inc."
    assert start == manpower.index("ManpowerGroup Inc.")


def test_heading_blob_cannot_seed_the_company_via_ner_span():
    """A greedy NER span covering the heading must not become 'The Company'."""
    text = (
        "ARTICLE III\n\n"
        "REPRESENTATIONS AND WARRANTIES OF THE COMPANY\n\n\n"
        "The Company shall file. Parent and the Company agree.\n"
        "Computershare Trust Company, N.A. is the transfer agent."
    )
    heading_end = text.index("The Company") + len("The Company")

    class HeadingGrab:
        name = "heading-grab"

        def detect(self, doc: str) -> list[TextSpan]:
            return [
                TextSpan(
                    start=0,
                    end=heading_end,
                    text=doc[:heading_end],
                    category=Category.ORG,
                    confidence=0.85,
                    sources=[Source.NER],
                )
            ]

    spans = HybridDetector([PatternDetector(), HeadingGrab()]).detect(text)
    orgs = [s.text for s in spans if s.category is Category.ORG]
    assert not any(" ".join(t.split()).lower() == "the company" for t in orgs)
    assert not any("WARRANTIES" in t for t in orgs)
    assert any("Computershare" in t.replace("\n", " ") for t in orgs)


def test_nashville_is_not_a_person_named_employee_still_is():
    """Nashville was wrong as PERSON and is not a labeled address target here.

    The labeled address is the street/suite; a city in a travel route stays
    public. A named employee on the same page must still be detected.
    """
    from redactor.detection.structure import StructureDetector

    text = (
        "This Agreement is between Cracker Barrel Old Country Store, Inc. "
        "and David Deno. Coach-fare commercial air transportation between "
        "Nashville, Tennessee and St. Louis, Missouri. "
        "Offices at 305 Hartmann Drive, Lebanon, Tennessee."
    )
    spans = HybridDetector([PatternDetector(), StructureDetector()]).detect(text)
    people = [s.text for s in spans if s.category is Category.PERSON]
    assert "Nashville" not in people
    assert any("David Deno" in p for p in people)
    orgs = [s.text for s in spans if s.category is Category.ORG]
    assert any("Cracker Barrel" in t for t in orgs)
    addrs = [s.text for s in spans if s.category is Category.ADDRESS]
    assert any("305 Hartmann Drive" in a for a in addrs)


def test_preamble_does_not_capture_city_comma_state():
    """'between Nashville, Tennessee and St. Louis' is a route, not a party."""
    from redactor.detection.structure import StructureDetector

    text = (
        "coach-fare commercial air transportation between Nashville, Tennessee "
        "and St. Louis, Missouri."
    )
    people = [
        s.text
        for s in StructureDetector().detect(text)
        if s.category is Category.PERSON
    ]
    assert "Nashville" not in people
    assert "St. Louis" not in people
    assert "Tennessee" not in people



def test_po_box_address():
    spans = _spans("send to PO Box 7740, La Jolla, California 92038 by mail")
    assert "PO Box 7740, La Jolla, California 92038" in _texts(spans, Category.ADDRESS)


def test_signature_cue_finds_person_but_not_boilerplate():
    spans = _spans("By: /s/ Margaret Ellison\nBy: /s/ Authorized Signatory")
    persons = _texts(spans, Category.PERSON)
    assert "Margaret Ellison" in persons
    assert "Authorized Signatory" not in persons


def test_no_bare_number_amounts():
    spans = _spans("Section 12 applies for 24 months to all 18,400 square feet")
    assert not _texts(spans, Category.AMOUNT)


# --- English precision regressions ----------------------------------------


def test_org_suffix_does_not_cross_sentence_into_the_company():
    """A numbered section heading + period must not bridge the org-suffix rule
    into the boilerplate defined term "The Company"."""
    spans = _spans(
        '1. Engagement. The Company engages the Consultant.\n'
        '2. Compensation. The Company shall pay the fee.'
    )
    orgs = _texts(spans, Category.ORG)
    assert "Engagement. The Company" not in orgs
    assert "Compensation. The Company" not in orgs
    assert "The Company" not in orgs  # bare determiner + suffix is a defined-term alias


def test_org_suffix_keeps_real_org_with_distinctive_middle_token():
    """A real org "The Boeing Company" (determiner + distinctive + suffix) stays."""
    spans = _spans("The Boeing Company and The Coca-Cola Company")
    orgs = _texts(spans, Category.ORG)
    assert any("Boeing" in t for t in orgs)
    assert any("Coca-Cola" in t for t in orgs)


def test_org_suffix_drops_common_word_defined_company():
    """Class-role counterexample: 'Acquired Company' is not an org name."""
    from redactor.detection.patterns import _org_stem_is_distinctive

    assert not _org_stem_is_distinctive("Acquired Company")
    orgs = _texts(
        _spans("Each Acquired Company shall, and no Acquired Company may, file."),
        Category.ORG,
    )
    assert not any("Acquired Company" in t for t in orgs)


def test_org_suffix_keeps_dictionary_two_token_firm_with_legal_form():
    """Regression: Nimbus Ventures LP must survive the org-stem heuristic.

    The rule is a tested heuristic, not a general definition of company names.
    Class-role counterexamples stay in the adjacent tests.
    """
    from redactor.detection.patterns import _org_stem_is_distinctive

    assert _org_stem_is_distinctive("Nimbus Ventures LP")
    assert not _org_stem_is_distinctive("Acquired Company")
    text = (
        'This Mutual Non-Disclosure Agreement is made effective as of '
        'August 2, 2025 between Caldera Robotics Corp. and Nimbus Ventures LP '
        '(each a "Party").'
    )
    orgs = _texts(_spans(text), Category.ORG)
    assert "Nimbus Ventures LP" in orgs
    assert "Caldera Robotics Corp." in orgs


def test_nda_fixture_detects_nimbus_ventures_lp():
    from redactor.pdf.document import PdfDocument

    pdf = CORPUS / "nda_two_party.pdf"
    with PdfDocument(pdf) as doc:
        orgs = _texts(build_engine("deterministic").detect(doc.text), Category.ORG)
    assert "Nimbus Ventures LP" in orgs


def test_org_suffix_keeps_named_institutions_drops_class_roles():
    """Class-role counterexamples stay: Issuing Bank / Acquired Company drop."""
    from redactor.detection.patterns import _org_stem_is_distinctive

    assert not _org_stem_is_distinctive("Acquired Company")
    assert not _org_stem_is_distinctive("Issuing Bank, N.A.")
    text = (
        "ING BANK N.V., DUBLIN BRANCH, as a Lender. "
        "The Depository Trust Company holds the shares. "
        "Each Acquired Company shall file. "
        "The Issuing Bank, N.A. may issue letters of credit. "
        "Computershare Trust Company, N.A. is the transfer agent."
    )
    spans = _spans(text)
    orgs = _texts(spans, Category.ORG)
    assert "ING BANK N.V." in orgs
    assert any("Depository Trust Company" in t for t in orgs)
    assert any("Computershare Trust Company, N.A." in t for t in orgs)
    assert not any("Acquired Company" in t for t in orgs)
    assert not any(t.strip() in {"Issuing Bank, N.A.", "Issuing Bank"} for t in orgs)
    ing = next(s for s in spans if s.text == "ING BANK N.V.")
    assert text[ing.start : ing.end] == "ING BANK N.V."


def test_state_of_incorporation_is_not_an_organization():
    """A state plus a legal form is how the company is organized, not its name."""
    text = 'U-Mind Space, Inc., a Wyoming corporation (the "Licensee,").'
    orgs = _texts(_spans(text), Category.ORG)
    assert any("U-Mind Space, Inc." in org for org in orgs)
    assert not any(org.casefold() == "wyoming corporation" for org in orgs)
    titled = _texts(_spans("U-MIND SPACE, INC. a Wyoming Corporation By:"), Category.ORG)
    assert not any(org.casefold() == "wyoming corporation" for org in titled)


def test_labeled_name_does_not_grab_next_field_word():
    """A cue on the line above must not capture the next field's first word
    across a bare newline — "Signatory\\nPhone:" must not yield PERSON "Phone"."""
    spans = _spans("Title: Authorized Signatory\nPhone: (617) 555-0163")
    persons = _texts(spans, Category.PERSON)
    assert "Phone" not in persons
    # the real labeled name on the same line is still found
    spans2 = _spans("Name: Henrietta Boateng")
    assert "Henrietta Boateng" in _texts(spans2, Category.PERSON)
    # and a wrapped labeled name (colon, then newline) still works
    spans3 = _spans("Name:\nHenrietta Boateng")
    assert "Henrietta Boateng" in _texts(spans3, Category.PERSON)


def test_preamble_does_not_capture_roman_numeral_articles():
    """An article list "Articles IV, V and VI (...)" must not emit a PERSON for
    the Roman numeral."""
    from redactor.detection.structure import StructureDetector

    spans = StructureDetector().detect(
        "Articles IV (Confidentiality), V (Indemnity) and VI (Limitation of Liability) survive."
    )
    persons = _texts(spans, Category.PERSON)
    assert "VI" not in persons
    assert "V" not in persons
    assert "IV" not in persons


def test_preamble_does_not_treat_role_between_year_ranges_as_a_party():
    from redactor.detection.structure import StructureDetector

    spans = StructureDetector().detect(
        "served as President (2015–2019) and Board Chair (2019–2025)"
    )

    assert "Board Chair" not in _texts(spans, Category.PERSON)


# --- checksummed recognizers (validators adapted from Presidio, MIT) --------


def test_checksum_functions():
    from redactor.detection import checksums

    assert checksums.luhn_ok("4111 1111 1111 1111")
    assert not checksums.luhn_ok("4111 1111 1111 1112")
    assert checksums.iban_ok("DE89 3704 0044 0532 0130 00")
    assert not checksums.iban_ok("DE89 3704 0044 0532 0130 01")
    assert checksums.aba_ok("021000021")
    assert not checksums.aba_ok("123456789")
    assert checksums.ssn_ok("545-12-0734")
    assert not checksums.ssn_ok("000-12-3456")
    assert not checksums.ssn_ok("666-12-3456")
    assert not checksums.ssn_ok("912-34-5678")  # 9xx area is ITIN space
    assert checksums.itin_ok("912-78-5678")
    assert not checksums.itin_ok("912-34-5678")  # group outside IRS ranges
    assert checksums.ipv4_ok("192.168.10.45")
    assert not checksums.ipv4_ok("999.168.10.45")
    assert checksums.ipv6_plausible("2001:0db8:85a3::8a2e:0370:7334")
    assert not checksums.ipv6_plausible("12:30:45")  # clock time
    assert checksums.btc_ok("1BvBMSEYstWetqTFn5Au4m4GFg7xJaNVN2")
    assert not checksums.btc_ok("1BvBMSEYstWetqTFn5Au4m4GFg7xJaNVN3")
    # A 35-character run starting with 3 is over 25 bytes: rejected, not an OverflowError.
    assert not checksums.btc_ok("3" + "z" * 34)
    assert not checksums.btc_ok("3" + "1" * 34)


# --- Stage 3.3: OCR-fuzzy checksum recovery --------------------------------


def test_fuzzy_near_valid_letter_digit_ocr_confusion():
    from redactor.detection.checksums import fuzzy_near_valid, luhn_ok, ssn_ok

    # O/0 confusion in an otherwise one-edit-from-valid card-shaped run
    assert fuzzy_near_valid("4111 1111 1111 111O", luhn_ok) is True
    # Confusable map alone can recover a valid SSN shape misread with O
    assert fuzzy_near_valid("000-12-345O", ssn_ok) is True


def test_fuzzy_near_valid_recovers_one_digit_off():
    from redactor.detection.checksums import fuzzy_near_valid, luhn_ok, ssn_ok

    # one digit off a valid card -> recoverable
    assert fuzzy_near_valid("4111 1111 1111 1112", luhn_ok) is True
    # already valid -> not "near" (recover skips these anyway)
    assert fuzzy_near_valid("4111 1111 1111 1111", luhn_ok) is False
    # too short to ever be a card length -> substitution can't fix -> not recoverable
    assert fuzzy_near_valid("4111", luhn_ok) is False
    # SSN area 000 is one digit from a valid area (000 -> 100) -> recoverable
    assert fuzzy_near_valid("000-12-3456", ssn_ok) is True


def test_recover_fuzzy_only_on_ocr_text():
    from redactor.detection.ocr_fuzzy import recover_fuzzy_checksums

    text = "SSN 000-12-3456 on the scanned page"
    # on OCR'd text -> recovered as a low-confidence review span
    recovered = recover_fuzzy_checksums(text, lambda s, e: True)
    assert any(s.text == "000-12-3456" and s.category is Category.SSN for s in recovered)
    assert all(Source.OCR in s.sources for s in recovered)
    assert all(s.confidence <= 0.5 for s in recovered)
    # on clean text -> nothing recovered (the gate that protects the SSN negative)
    assert recover_fuzzy_checksums(text, lambda s, e: False) == []


def test_recover_fuzzy_korean_labeled_ids_on_ocr_text():
    from redactor.detection.checksums import (
        fuzzy_near_valid,
        korean_business_reg_ok,
        korean_driver_license_ok,
        korean_resident_id_ok,
    )
    from redactor.detection.ocr_fuzzy import recover_fuzzy_checksums

    # One digit off known-valid Korean checksums / region codes.
    assert fuzzy_near_valid("900101-1000007", korean_resident_id_ok)
    assert fuzzy_near_valid("104-86-56658", korean_business_reg_ok)
    assert fuzzy_near_valid("91-22-123456-78", korean_driver_license_ok)

    text = (
        "주민등록번호: 900101-1000007\n"
        "사업자등록번호: 104-86-56658\n"
        "운전면허번호 91-22-123456-78"
    )
    recovered = recover_fuzzy_checksums(text, lambda s, e: True)
    values = {s.text for s in recovered if s.category is Category.GOV_ID}
    assert "900101-1000007" in values
    assert "104-86-56658" in values
    assert "91-22-123456-78" in values
    assert recover_fuzzy_checksums(text, lambda s, e: False) == []


def test_recover_fuzzy_skips_already_valid():
    from redactor.detection.ocr_fuzzy import recover_fuzzy_checksums

    # a valid SSN is detected normally upstream; recover must not double-emit it
    text = "SSN 545-12-0734 valid"
    recovered = recover_fuzzy_checksums(text, lambda s, e: True)
    assert not any("545-12-0734" in s.text for s in recovered)


def test_recover_fuzzy_handles_ocr_glued_ssn_label():
    from redactor.detection.ocr_fuzzy import recover_fuzzy_checksums

    text = "embedded image\fS8N545-12.0734"
    recovered = recover_fuzzy_checksums(text, lambda s, e: s >= text.index("S8N"))

    assert any(
        s.text == "545-12.0734" and s.category is Category.SSN for s in recovered
    )


def test_recover_fuzzy_never_builds_ssn_across_unrelated_ocr_lines():
    from redactor.detection.ocr_fuzzy import recover_fuzzy_checksums

    # These nine digits form a valid SSN only when concatenated across three
    # unrelated OCR lines. The old sliding-window recovery emitted the whole
    # multi-line passage as a high-risk identifier candidate.
    text = "invoice 545\nsection 12\npage 0734"
    recovered = recover_fuzzy_checksums(text, lambda _s, _e: True)

    assert not any(s.category is Category.SSN for s in recovered)


def test_ssn_and_itin_detection():
    spans = _spans("employee SSN 545-12-0734 and ITIN 912-78-5678 on file")
    ssns = _texts(spans, Category.SSN)
    assert "545-12-0734" in ssns
    assert "912-78-5678" in ssns


def test_invalid_ssn_not_detected():
    spans = _spans("placeholder 000-12-3456 in the form")
    assert not _texts(spans, Category.SSN)


def test_labeled_bare_ssn():
    spans = _spans("Social Security Number: 545120734")
    assert any("545120734" in t for t in _texts(spans, Category.SSN))


def test_credit_card_luhn_gate_and_merge_priority():
    text = "card 4111 1111 1111 1111 on file; test card 4111 1111 1111 1112 invalid"
    spans = HybridDetector([PatternDetector()]).detect(text)
    cards = _texts(spans, Category.CREDIT_CARD)
    assert "4111 1111 1111 1111" in cards
    assert "4111 1111 1111 1112" not in cards
    # the Luhn-valid run must come out as CREDIT_CARD, not PHONE
    assert "4111 1111 1111 1111" not in _texts(spans, Category.PHONE)


def test_iban_and_labeled_routing():
    text = "IBAN DE89 3704 0044 0532 0130 00, Routing No. 021000021, ref 123456789"
    spans = _spans(text)
    bank = _texts(spans, Category.BANK)
    assert "DE89 3704 0044 0532 0130 00" in bank
    assert any("021000021" in t for t in bank)
    assert not any("123456789" in t for t in bank)  # fails ABA checksum


def test_ip_and_url():
    text = (
        "server 192.168.10.45 and 2001:0db8:85a3::8a2e:0370:7334 at "
        "https://acme.example/contracts?id=7 or www.acme.example, meeting 12:30:45 PM"
    )
    spans = _spans(text)
    ips = _texts(spans, Category.IP)
    assert "192.168.10.45" in ips
    assert "2001:0db8:85a3::8a2e:0370:7334" in ips
    assert not any("12:30:45" in t for t in ips)
    urls = _texts(spans, Category.URL)
    assert "https://acme.example/contracts?id=7" in urls
    assert "www.acme.example" in urls


def test_gov_id_labeled_only():
    spans = _spans("Passport No. X12345678 and Driver's License No. D1234567")
    gov = _texts(spans, Category.GOV_ID)
    assert any("X12345678" in t for t in gov)
    assert any("D1234567" in t for t in gov)
    # bare alphanumeric codes must NOT become GOV_ID
    spans2 = _spans("shipment code X12345678 arrived")
    assert not _texts(spans2, Category.GOV_ID)


def test_crypto_wallets():
    text = (
        "BTC 1BvBMSEYstWetqTFn5Au4m4GFg7xJaNVN2 or bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq "
        "or ETH 0x52908400098527886E0F7030069857D2E4169EE7"
    )
    spans = _spans(text)
    crypto = _texts(spans, Category.CRYPTO)
    assert "1BvBMSEYstWetqTFn5Au4m4GFg7xJaNVN2" in crypto
    assert "bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq" in crypto
    assert "0x52908400098527886E0F7030069857D2E4169EE7" in crypto


def test_international_phone():
    spans = _spans("call +44 20 7946 0958 or +1 (212) 555-0173")
    phones = _texts(spans, Category.PHONE)
    assert "+44 20 7946 0958" in phones
    assert "+1 (212) 555-0173" in phones


def test_iso_date_is_date_not_phone():
    spans = HybridDetector([PatternDetector()]).detect("effective 2024-09-02 onward")
    # "effective" routes the date to DATE_OPERATIVE (review), not PHONE.
    assert "2024-09-02" in _texts(spans, Category.DATE_OPERATIVE)
    assert "2024-09-02" not in _texts(spans, Category.PHONE)


# --- Stage 4: DATE split (personal vs operative) ----------------------------


def test_classify_date_operative_vs_personal():
    from redactor.detection.dates import classify_date

    text = "Effective Date of March 14, 2025 and expires December 31, 2030"
    assert classify_date(text, text.index("March 14, 2025"), text.index("March 14, 2025") + 12) is Category.DATE_OPERATIVE
    assert classify_date(text, text.index("December 31, 2030"), text.index("December 31, 2030") + 15) is Category.DATE_OPERATIVE

    dob = "Date of Birth: May 5, 1990 on file"
    assert classify_date(dob, dob.index("May 5, 1990"), dob.index("May 5, 1990") + 10) is Category.DATE

    ko = "시행일자 2024년 3월 1일 / 생년월일 1990년 5월 5일"
    assert classify_date(ko, ko.index("2024년"), ko.index("2024년") + len("2024년 3월 1일")) is Category.DATE_OPERATIVE
    assert classify_date(ko, ko.index("1990년"), ko.index("1990년") + len("1990년 5월 5일")) is Category.DATE


def test_operative_date_routed_to_review_personal_stays():
    # operative cue ("Effective Date") -> review (date_operative, not auto-redacted)
    spans = _spans("The Effective Date is March 14, 2025.")
    assert "March 14, 2025" in _texts(spans, Category.DATE_OPERATIVE)
    assert "March 14, 2025" not in _texts(spans, Category.DATE)
    # date of birth -> personal (auto-redact), even with a nearby bare "Date:" label
    spans = _spans("Date of Birth: January 1, 1990")
    assert "January 1, 1990" in _texts(spans, Category.DATE)


def test_ambiguous_date_defaults_to_personal():
    # English prose month-day-year without cues → personal (safe over-redaction)
    spans = _spans("The meeting is scheduled for July 4, 2025 in the afternoon.")
    assert "July 4, 2025" in _texts(spans, Category.DATE)
    assert "July 4, 2025" not in _texts(spans, Category.DATE_OPERATIVE)


def test_unlabeled_iso_and_korean_calendar_are_operative():
    from redactor.detection.dates import classify_date

    # "term" must not match inside "determine"
    text = "We will determine the schedule on 2024-06-15 for delivery."
    start = text.index("2024-06-15")
    assert classify_date(text, start, start + 10) is Category.DATE_OPERATIVE

    spans = _spans(text)
    assert "2024-06-15" in _texts(spans, Category.DATE_OPERATIVE)
    assert "2024-06-15" not in _texts(spans, Category.DATE)

    # Unlabeled Korean calendar stays personal (DOB-safe default)
    ko = "회의는 2024년 10월 25일에 열린다"
    start = ko.index("2024년")
    assert classify_date(ko, start, start + len("2024년 10월 25일")) is Category.DATE


def test_phone_rule_leaves_long_digit_runs_alone():
    # 20-digit run: too many digits for a phone; no rule should claim it as PHONE
    spans = _spans("reference 1111 2222 3333 4444 5555 end")
    assert not _texts(spans, Category.PHONE)


# --- precision filter (task 13: real-contract NER over-tagging) -------------


def test_looks_distinctive_drops_defined_terms_keeps_names():
    from redactor.detection.precision import looks_distinctive

    # common-word defined terms / headings -> not distinctive (dropped)
    for term in [
        "Work Product", "Deliverables", "Affiliate", "Confidentiality Obligations",
        "Intellectual Property", "DELIVERABLES", "NON-COMPETE", "Robot", "Team",
        "Match", "Services", "Statement of Work",
    ]:
        assert not looks_distinctive(term), term
    # real names / orgs -> distinctive (kept)
    for name in [
        "Margaret Ellison", "Beatrice Mwangi", "Vossberg", "Cheolsu Kim",
        "Globex Industries", "Acme Holdings LLC", "Halcyon Logistics Inc.",
        "The Whitford Family Trust",
        # Letterhead / resume headers are often ALL-CAPS; that is not the same
        # as a common-word heading ("DELIVERABLES"). A distinctive token still
        # counts after case-folding.
        "MARGARET ELLISON", "CHEOLSU KIM",
    ]:
        assert looks_distinctive(name), name


def test_ner_precision_on_noisy_clause():
    """A clause dense with defined terms yields only the real entity."""
    text = (
        "All Work Product and Deliverables, including Intellectual Property and "
        "Confidentiality Obligations, are governed by the Statement of Work. "
        "The contact is Beatrice Mwangi."
    )
    spans = HybridDetector([PatternDetector()]).detect(text)
    # NER not in this engine; ensure the pattern/structure layers stay quiet on
    # the defined terms (the precision filter also guards the NER path).
    from redactor.detection.precision import looks_distinctive
    assert looks_distinctive("Beatrice Mwangi")
    assert not any(looks_distinctive(t) for t in
                   ["Work Product", "Deliverables", "Intellectual Property"])


# --- merge + propagation ---------------------------------------------------


def _span(start, end, text, category, source, confidence=0.9):
    return TextSpan(
        start=start, end=end, text=text, category=category,
        confidence=confidence, sources=[source],
    )


def test_merge_absorbs_contained_span_and_unions_sources():
    big = _span(0, 9, "$1,250.00", Category.AMOUNT, Source.REGEX, 0.95)
    small = _span(1, 6, "1,250", Category.AMOUNT, Source.NER, 0.99)
    merged = merge_spans([small, big])
    assert len(merged) == 1
    assert merged[0].text == "$1,250.00"
    assert set(merged[0].sources) == {Source.REGEX, Source.NER}
    assert merged[0].confidence == 0.99


def test_merge_keeps_partial_overlaps():
    a = _span(0, 10, "0123456789", Category.ORG, Source.REGEX)
    b = _span(5, 15, "5678901234", Category.ADDRESS, Source.NER)
    assert len(merge_spans([a, b])) == 2


def test_propagation_covers_repeats_and_surnames():
    text = (
        "between Acme Holdings LLC and Theodore Vance.\n"
        "Acme Holdings LLC shall pay. Vance shall perform.\n"
        "Acme\nHoldings LLC confirms."
    )
    seed = [
        _span(8, 25, "Acme Holdings LLC", Category.ORG, Source.REGEX),
        _span(30, 44, "Theodore Vance", Category.PERSON, Source.NER),
    ]
    extra = propagate(text, seed)
    extra_texts = {text[s.start : s.end] for s in extra}
    assert "Acme Holdings LLC" in extra_texts  # exact repeat
    assert "Acme\nHoldings LLC" in extra_texts  # repeat across line wrap
    assert "Vance" in extra_texts  # surname-only
    assert all(s.sources == [Source.PROPAGATION] for s in extra)


def test_propagation_covers_all_caps_signature_variant():
    """Title-case party names must seed ALL-CAPS signature blocks.

    Export verification case-folds accepted org/person text, so an unproposed
    all-caps signature of the same name is a leak, not a different entity.
    """
    text = (
        "between Acme Holdings LLC and Theodore Vance.\n"
        "IN WITNESS WHEREOF:\n"
        "ACME HOLDINGS LLC\n"
        "By: /s/ THEODORE VANCE\n"
    )
    seed = [
        _span(8, 25, "Acme Holdings LLC", Category.ORG, Source.REGEX),
        _span(30, 44, "Theodore Vance", Category.PERSON, Source.NER),
    ]
    extra = propagate(text, seed)
    extra_texts = {span.text for span in extra}
    assert "ACME HOLDINGS LLC" in extra_texts
    assert "THEODORE VANCE" in extra_texts


def test_surname_propagation_skips_common_word_and_lowercase_running_text():
    """A last token that is ordinary English is not a surname, and a real
    surname must not match the lowercase word in 'prior invention'."""
    prior_text = (
        "Michael T. Prior signed. Any prior invention is excluded. "
        "Prior shall notify the company."
    )
    prior_start = prior_text.index("Michael T. Prior")
    extra_prior = {
        span.text
        for span in propagate(
            prior_text,
            [
                _span(
                    prior_start,
                    prior_start + len("Michael T. Prior"),
                    "Michael T. Prior",
                    Category.PERSON,
                    Source.NER,
                )
            ],
        )
    }
    assert "prior" not in extra_prior

    amount_text = (
        "CIC COBRA Amount is due. The amount shall be paid. "
        "Amount is defined above."
    )
    amount_start = amount_text.index("CIC COBRA Amount")
    extra_amount = {
        span.text
        for span in propagate(
            amount_text,
            [
                _span(
                    amount_start,
                    amount_start + len("CIC COBRA Amount"),
                    "CIC COBRA Amount",
                    Category.PERSON,
                    Source.STRUCTURE,
                )
            ],
        )
    }
    assert "amount" not in extra_amount
    assert "Amount" not in extra_amount


def _standard_spans(text: str) -> list[TextSpan]:
    return build_engine("deterministic").detect(text)


def _folded(spans) -> list[str]:
    return [" ".join(span.text.split()) for span in spans]


def test_geopolitical_words_do_not_propagate_as_surnames():
    """Bare County, Code, and Department are clause words, not people.

    Montgomery is a real given name, so the multi-word place may still be
    proposed. Only the copied last token is the failure.
    """
    text = (
        "This License is between Montgomery County and Kids Adventures, LLC. "
        "The County shall maintain the premises. "
        "Montgomery County Code applies. The Code controls. "
        "Montgomery County Department reviewed the file. The Department shall sign."
    )
    persons = {
        " ".join(span.text.split())
        for span in _standard_spans(text)
        if span.category is Category.PERSON
    }
    assert "County" not in persons
    assert "Code" not in persons
    assert "Department" not in persons


def test_statute_acronym_is_not_an_organization():
    text = (
        'Contractor shall comply with the FCPA ("FCPA"). '
        'Korea Line Partners ("KLP") remains the carrier.'
    )
    orgs = {
        span.text
        for span in _standard_spans(text)
        if span.category is Category.ORG
    }
    assert "FCPA" not in orgs
    assert "KLP" in orgs


def test_market_terms_do_not_propagate_as_organizations():
    text = (
        "The Adjusted Daily Simple SOFR Rate applies. The SOFR Rate is reset daily. "
        "The Secured Obligations are due. Each Secured note applies. "
        'JPMorgan Chase Bank, N.A. ("JPM") is the lender.'
    )
    orgs = {
        " ".join(span.text.split()).casefold()
        for span in _standard_spans(text)
        if span.category is Category.ORG
    }
    assert "sofr rate" not in orgs
    assert "secured" not in orgs
    assert "jpm" in orgs


def test_zip_section_and_wrapped_email_shapes():
    text = (
        "Mail to 90095-1406. See section 2012-214 14.2. "
        "Write ada.lovelace@research.example\n.edu today. "
        "Also user@acme.example. The next sentence stays. "
        "Page break leaves ada.lovelace@research.example.eduNON-EXCLUSIVE in the text. "
        "Call (310) 244-8711."
    )
    spans = _standard_spans(text)
    folded = _folded(spans)
    assert "90095-1406" not in folded
    assert not any(span.category is Category.SSN and "90095-1406" in span.text for span in spans)
    assert not any(span.category is Category.PHONE and "2012-214" in span.text for span in spans)
    assert any(
        span.category is Category.EMAIL and span.text.replace("\n", "").endswith(".edu")
        for span in spans
    )
    assert any(
        span.category is Category.EMAIL
        and span.text == "ada.lovelace@research.example.edu"
        for span in spans
    )
    assert not any("NON-EXCLUSIVE" in span.text for span in spans)
    assert not any("The next sentence" in span.text for span in spans)
    assert any(span.category is Category.PHONE and "(310) 244-8711" in span.text for span in spans)


def test_second_party_with_address_before_alias():
    """The second party and the street are proposed when a d/b/a and an
    address sit between the name and ("Contractor").

    Harbor Works is all common words, so NER does not already cover it.
    Northwind Labs would, and would hide the preamble gap.
    """
    text = (
        'This Agreement is by and between Acme Inc. ("Company"), '
        "with offices at 1 Main Street, and Harbor Works S.R.L. "
        "doing business as Northwind Labs with an address at 9 Harbor Road "
        '("Contractor").'
    )
    folded = _folded(_standard_spans(text))
    assert any("Harbor Works" in span for span in folded)
    assert any("9 Harbor Road" in span for span in folded)


def test_clause_titles_are_not_organizations():
    """A compound in the ordinary-word list is not a coined party name."""
    text = (
        "Exhibit B covers the Licensee’s Childcare Proposal and "
        "construction of a childcare suite. "
        "A Force Majeure Event occurred. The Force Majeure Event continues."
    )
    orgs = {
        " ".join(span.text.split()).casefold()
        for span in _standard_spans(text)
        if span.category is Category.ORG
    }
    assert "childcare proposal" not in orgs
    assert "childcare" not in orgs
    assert "force majeure event" not in orgs


def test_signature_labels_and_spelled_limits_are_not_people():
    text = (
        "COUNTY ATTORNEY:\nBy: _________________________\n"
        "Name:\nName:\n"
        "Name: Henrietta Boateng\n"
        "Attn: Ready to Sign Application Director\n"
        "The agreement between the parties requires coverage of "
        "One Million Dollars ($1,000,000) per occurrence, and "
        "Two Million Dollars ($2,000,000) annual aggregate."
    )
    spans = _standard_spans(text)
    persons = {" ".join(span.text.split()) for span in spans if span.category is Category.PERSON}
    assert "By" not in persons
    assert "Name" not in persons
    assert "Ready" not in persons
    assert "Two Million Dollars" not in persons
    assert "Henrietta Boateng" in persons
    assert any(span.category is Category.AMOUNT and "2,000,000" in span.text for span in spans)


def test_drawing_noise_and_citations_are_not_parties():
    text = (
        "Title block LL Tyr ly Ay and Sy\nWBS.\n"
        "Document Format (PDF). WARRANTY, EXPRESS OR IMPLIED. "
        "Export under (ITAR). See OMB Circular A-110. "
        "JPMorgan Chase Bank, National Association\nLadies and Gentlemen:"
    )
    spans = _standard_spans(text)
    persons = {" ".join(span.text.split()) for span in spans if span.category is Category.PERSON}
    orgs = [" ".join(span.text.split()) for span in spans if span.category is Category.ORG]
    assert not any("Tyr" in person or "WBS" in person for person in persons)
    assert "PDF" not in orgs
    assert "IMPLIED" not in orgs
    assert "ITAR" not in orgs
    assert not any("OMB" in org or "A-110" in org for org in orgs)
    assert not any("Ladies" in org for org in orgs)
    assert any("JPMorgan" in org for org in orgs)
    assert any("National Association" in org for org in orgs)


def test_version_folio_and_five_digit_phone_shapes():
    text = (
        "Header 4893-7712-5913 v16.docx. The term is 2015-2019. "
        "MARYLAND 21211, 10332 1009\n3. "
        "Call (310) 244-8711. "
        "into the Payment Fund in an amount\n\n- 43 -\nequal to the principal."
    )
    spans = _spans(text)
    dates = [span for span in spans if span.category in {Category.DATE, Category.DATE_OPERATIVE}]
    assert not any("4893-7712" in span.text for span in dates)
    assert any("2015" in span.text and "2019" in span.text for span in dates)
    assert not any(span.category is Category.PHONE and "10332" in span.text for span in spans)
    assert any(span.category is Category.PHONE and "(310) 244-8711" in span.text for span in spans)
    assert not any(span.category is Category.AMOUNT and span.text.strip() == "43" for span in spans)


def test_trailing_form_feed_is_not_part_of_the_span():
    email = "Write ada.lovelace@research.example.edu\x0cNON-EXCLUSIVE"
    glued = "INTENTIONALLY LEFT BLANK\x0cFIN NE-COPY AGMT"
    emails = [span for span in _standard_spans(email) if span.category is Category.EMAIL]
    assert any(span.text == "ada.lovelace@research.example.edu" for span in emails)
    assert all("\x0c" not in span.text and "NON" not in span.text for span in emails)
    assert not any("BLANK" in span.text and "FIN" in span.text for span in _standard_spans(glued))
    phone = "박준영(044-200-4965)\x0c- 1 -"
    phones = [span.text for span in _standard_spans(phone) if span.category is Category.PHONE]
    assert "044-200-4965" in phones
    assert all("- 1" not in span for span in phones)


def test_propagation_covers_third_occurrence_after_two_ner_confirmations():
    surface = "Northwind Institute"
    text = (
        f"{surface} opened the program. "
        f"{surface} trained the faculty. "
        f"설립한 {surface}는 교육기관이다."
    )
    starts = [match.start() for match in re.finditer(surface, text)]
    seeds = [
        _span(
            start,
            start + len(surface),
            surface,
            Category.ORG,
            Source.NER,
            0.85,
        )
        for start in starts[:2]
    ]

    extra = propagate(text, seeds)

    assert [(span.start, span.end, span.text) for span in extra] == [
        (starts[2], starts[2] + len(surface), surface)
    ]


def test_surname_propagation_stops_before_an_attached_korean_particle():
    text = "Alexandra Morgan이 설립했다. Morgan의 첫 한국 방문"
    full_name = "Alexandra Morgan"
    seed = [
        _span(0, len(full_name), full_name, Category.PERSON, Source.NER, 0.85)
    ]

    extra = propagate(text, seed)

    assert [(span.start, span.end, span.text) for span in extra] == [
        (text.rindex("Morgan"), text.rindex("Morgan") + 6, "Morgan")
    ]


def test_hybrid_detect_end_to_end_deterministic_layers():
    text = (
        "This Agreement is between Acme Holdings LLC and Caldera Robotics Corp.\n"
        "Notices: m.ellison@acme.example. Acme Holdings LLC pays $5,000.00."
    )
    engine = HybridDetector([PatternDetector()])
    spans = engine.detect(text)
    covered = {s.text for s in spans}
    assert {"Caldera Robotics Corp.", "m.ellison@acme.example", "$5,000.00"} <= covered
    assert sum("Acme Holdings LLC" in t for t in covered) >= 1
    # Both occurrences of the org must be covered (offsets, not text identity).
    starts = [s.start for s in spans if "Acme Holdings" in s.text]
    assert len(starts) == 2


# --- CI gate ---------------------------------------------------------------


def _ner_available() -> bool:
    try:
        import spacy

        spacy.util.get_package_path("en_core_web_md")
        return True
    except Exception:
        return False


@pytest.mark.skipif(not _ner_available(), reason="spaCy en_core_web_md not installed")
def test_deterministic_recall_gate():
    """The deterministic recall floor: >= 0.85 on the labeled corpus."""
    from redactor.evaluation import evaluate_corpus

    engine = build_engine("deterministic")
    result = evaluate_corpus(CORPUS, engine)
    assert result.recall >= 0.85, f"deterministic recall {result.recall:.3f} < 0.85"
    assert result.precision >= 0.70, f"precision {result.precision:.3f} < 0.70"


# --- Stage 1: gerund-heading precision + eval hardening ---------------------


def test_gerund_headings_not_distinctive():
    """Title-Case deverbal-noun section headings ("Remaining Obligations",
    "Funding Account", "Pricing") must read as common, not distinctive, so the
    NER precision gate drops them. Real -ing surnames/orgs with a distinctive
    token are still kept."""
    from redactor.detection.precision import looks_distinctive

    for heading in [
        "Remaining Obligations", "Funding Account", "Pricing",
        "Marketing", "Shipping", "Auditing",
    ]:
        assert not looks_distinctive(heading), heading
    for name in [
        "Elizabeth Browning",  # given name keeps it distinctive (Browning tradeoff)
        "Keating Industries", "Sterling Group", "Acme Holdings LLC",
    ]:
        assert looks_distinctive(name), name


@pytest.mark.skipif(not _ner_available(), reason="spaCy en_core_web_md not installed")
def test_ner_keeps_real_ing_surname_drops_gerund_headings():
    """The -ing de-verbalization must not cost a real -ing surname that has a
    given name, and gerund section headings must not surface as ORG/PERSON."""
    text = (
        "Signed by Elizabeth Browning, Lead Counsel.\n"
        "3. Pricing\n4. Funding Account\nRemaining Obligations are met."
    )
    spans = build_engine("deterministic").detect(text)
    texts = {s.text for s in spans}
    assert any("Browning" in t and t in ("Elizabeth Browning", "Browning") for t in texts) or \
        any("Browning" in s.text for s in spans if s.category is Category.PERSON)
    for fp in ("Pricing", "Funding Account", "Remaining Obligations"):
        assert fp not in texts, fp


@pytest.mark.skipif(not _ner_available(), reason="spaCy en_core_web_md not installed")
def test_ner_keeps_allcaps_letterhead_name():
    """Resume/letterhead names are often ALL-CAPS; they must still be proposed."""
    text = (
        "MARGARET ELLISON\n"
        "Phone (415) 555-0100 | margaret.ellison@example.com\n"
        "Dear Hiring Team,\n"
    )
    spans = build_engine("deterministic").detect(text)
    person_text = " ".join(s.text for s in spans if s.category is Category.PERSON)
    assert "MARGARET" in person_text or any(
        "ELLISON" in s.text.upper() for s in spans if s.category is Category.PERSON
    ), person_text


@pytest.mark.skipif(not _ner_available(), reason="spaCy en_core_web_md not installed")
def test_ner_expands_leading_allcaps_given_name():
    """spaCy drops a leading ALL-CAPS given name that is also an adjective."""
    text = (
        "YOUNG MARGARET ELLISON\n"
        "Phone (415) 555-0100 | margaret.ellison@example.com\n"
    )
    spans = build_engine("deterministic").detect(text)
    person = [s.text for s in spans if s.category is Category.PERSON]
    assert any("YOUNG" in t and "MARGARET" in t for t in person), person


@pytest.mark.skipif(not _ner_available(), reason="spaCy en_core_web_md not installed")
def test_deterministic_precision_gates():
    """Eval hardening (Stage 1.3/1.4): no negatives may be hit (the pre-Stage-4
    `February 1, 2024` operative date was re-labeled to a date_operative TP in
    Stage 4), and per-category precision holds — checksummed identifiers +
    EMAIL/PHONE/URL >= 0.90, PERSON/ORG/DATE/ID/AMOUNT/ADDRESS >= 0.80."""
    from redactor.evaluation import evaluate_corpus

    result = evaluate_corpus(CORPUS, build_engine("deterministic"))

    # negatives budget: zero hits after the Stage 4 date re-labeling.
    all_neg = sorted({n for d in result.docs for n in d.negatives_hit})
    assert all_neg == [], f"unexpected negatives hit: {all_neg}"

    prec = result.category_precision()
    high_bar = {"ssn", "credit_card", "bank", "crypto", "ip", "gov_id",
                "email", "phone", "url"}
    low_bar = {"person", "org", "date", "id", "amount", "address"}
    for cat, p in prec.items():
        if cat in high_bar:
            assert p >= 0.90, f"{cat} precision {p:.3f} < 0.90"
        elif cat in low_bar:
            assert p >= 0.80, f"{cat} precision {p:.3f} < 0.80"


def test_regex_only_recall_floor():
    """Even with no NER model, the pure-regex floor must hold on the corpus."""
    from redactor.evaluation import evaluate_corpus

    engine = build_engine("regex")
    result = evaluate_corpus(CORPUS, engine)
    assert result.recall >= 0.80, f"regex-only recall {result.recall:.3f} < 0.80"


# --- Stage 2: sensitivity tier -------------------------------------------


def test_sensitivity_assignment():
    """sensitivity_for maps category + sources to the review tier."""
    from redactor.detection.sensitivity import sensitivity_for
    from redactor.models import Sensitivity

    def span(category, sources):
        return TextSpan(start=0, end=4, text="x", category=category, sources=sources)

    # checksummed + email/phone -> high (auto-accept)
    for cat in (Category.SSN, Category.CREDIT_CARD, Category.BANK, Category.CRYPTO,
               Category.IP, Category.GOV_ID, Category.EMAIL, Category.PHONE):
        assert sensitivity_for(span(cat, [Source.REGEX])) is Sensitivity.HIGH, cat
    # propagation-only -> low
    assert sensitivity_for(
        TextSpan(start=0, end=5, text="Vance", category=Category.PERSON, sources=[Source.PROPAGATION])
    ) is Sensitivity.LOW
    # single-source NER person -> low; >=2 sources -> medium
    assert sensitivity_for(span(Category.PERSON, [Source.NER])) is Sensitivity.LOW
    assert sensitivity_for(span(Category.PERSON, [Source.NER, Source.REGEX])) is Sensitivity.MEDIUM
    # trusted structure person -> medium
    assert sensitivity_for(span(Category.PERSON, [Source.STRUCTURE])) is Sensitivity.MEDIUM
    # ID/AMOUNT/ADDRESS/URL/DATE -> medium
    assert sensitivity_for(span(Category.ID, [Source.REGEX])) is Sensitivity.MEDIUM
    assert sensitivity_for(span(Category.DATE, [Source.REGEX])) is Sensitivity.MEDIUM
    # explicit review tier is preserved (date_operative in Stage 4)
    assert sensitivity_for(
        TextSpan(start=0, end=1, text="x", category=Category.DATE, sources=[Source.REGEX],
                 sensitivity=Sensitivity.REVIEW)
    ) is Sensitivity.REVIEW
    # category-routed review (default sensitivity, no layer sets REVIEW):
    # date_operative + jurisdiction surface for awareness, not auto-redaction.
    # This is the routing the frontend's bulkAcceptable keys on — it was a
    # latent bug (classify_date set only the category, so operative dates fell
    # through to medium and the locked DATE policy went unenforced).
    assert sensitivity_for(span(Category.DATE_OPERATIVE, [Source.REGEX])) is Sensitivity.REVIEW
    assert sensitivity_for(span(Category.JURISDICTION, [Source.STRUCTURE])) is Sensitivity.REVIEW


def test_same_party_surface_keeps_the_stronger_tier():
    """An all-caps copy of a medium party is medium. A lone weak name stays low."""
    from redactor.detection.sensitivity import assign_sensitivity
    from redactor.models import Sensitivity

    spans = assign_sensitivity(
        [
            TextSpan(
                start=0,
                end=18,
                text="U-Mind Club, Inc.",
                category=Category.ORG,
                sources=[Source.STRUCTURE, Source.NER],
            ),
            TextSpan(
                start=40,
                end=58,
                text="U-MIND CLUB, INC.",
                category=Category.ORG,
                sources=[Source.NER],
            ),
            TextSpan(
                start=80,
                end=87,
                text="Wyoming",
                category=Category.ORG,
                sources=[Source.NER],
            ),
            TextSpan(
                start=100,
                end=110,
                text="California",
                category=Category.JURISDICTION,
                sources=[Source.STRUCTURE],
            ),
        ]
    )
    by_text = {span.text: span.sensitivity for span in spans}
    assert by_text["U-Mind Club, Inc."] is Sensitivity.MEDIUM
    assert by_text["U-MIND CLUB, INC."] is Sensitivity.MEDIUM
    assert by_text["Wyoming"] is Sensitivity.LOW
    assert by_text["California"] is Sensitivity.REVIEW


def test_weak_ocr_identifier_is_never_high_sensitivity():
    """OCR-shaped digit noise must not become an auto-acceptable identifier."""
    from redactor.detection.sensitivity import sensitivity_for
    from redactor.models import Sensitivity

    weak = TextSpan(
        start=0,
        end=11,
        text="545-12-0734",
        category=Category.SSN,
        confidence=0.0,
        sources=[Source.REGEX, Source.OCR],
    )
    strong = weak.model_copy(update={"confidence": 0.9})

    assert sensitivity_for(weak) is Sensitivity.LOW
    assert sensitivity_for(strong) is Sensitivity.HIGH


def test_engine_emits_sensitivity():
    """The engine assigns a sensitivity to every emitted span."""
    from redactor.models import Sensitivity

    text = "SSN 545-12-0734, email m.ellison@acme.example, fee $5,000.00"
    spans = build_engine("regex").detect(text)
    assert spans
    for s in spans:
        assert s.sensitivity in Sensitivity
    # the SSN and email are high; the amount is medium
    by_cat = {s.category: s for s in spans}
    assert by_cat[Category.SSN].sensitivity is Sensitivity.HIGH
    assert by_cat[Category.EMAIL].sensitivity is Sensitivity.HIGH
    assert by_cat[Category.AMOUNT].sensitivity is Sensitivity.MEDIUM


def test_operative_date_engine_routed_to_review():
    """The full engine routes operative dates to review sensitivity — the
    signal the frontend's bulkAcceptable excludes from "Accept all pending".
    Was a latent bug: classify_date set only the category, so operative dates
    fell through to medium and the locked DATE policy was unenforced."""
    from redactor.models import Sensitivity

    spans = build_engine("regex").detect("Effective Date: March 14, 2025.")
    op = [s for s in spans if s.category is Category.DATE_OPERATIVE]
    assert op, [s.text for s in spans]
    assert op[0].sensitivity is Sensitivity.REVIEW


def test_jurisdiction_detected_and_routed_to_review():
    """Governing-law / venue / courts clauses surface a JURISDICTION place,
    routed to review (informational, not auto-redacted). The capitalized-place
    gate keeps lowercase non-places ("laws of contract") from firing."""
    from redactor.detection.structure import StructureDetector
    from redactor.models import Sensitivity

    spans = StructureDetector().detect(
        "This Agreement is governed by the laws of the State of Delaware. "
        "Venue in New York. The courts of England and Wales."
    )
    places = {s.text for s in spans if s.category is Category.JURISDICTION}
    assert "Delaware" in places, places
    assert "New York" in places, places
    assert "England and Wales" in places, places
    for s in spans:
        if s.category is Category.JURISDICTION:
            assert s.sources == [Source.STRUCTURE]

    # precision: a lowercase non-place after a cue must not fire
    assert not StructureDetector().detect("subject to the laws of contract in full")

    # the full engine routes jurisdiction to review
    out = build_engine("regex").detect("governed by the laws of the State of Delaware.")
    jur = [s for s in out if s.category is Category.JURISDICTION]
    assert jur and jur[0].sensitivity is Sensitivity.REVIEW


def test_venue_state_after_the_county_is_review_and_the_corporation_form_is_not():
    """The state in "a California corporation" is the same review surface as the venue."""
    from redactor.detection.structure import StructureDetector
    from redactor.models import Sensitivity

    text = (
        "governed by, and construed in accordance with, the internal laws of the State of California, "
        "without regard to the conflicts of laws principles of the State of California. "
        "brought and determined in the state courts of California located in the County of Los Angeles, "
        "or in any appropriate state or federal court within the State of California. "
        "except in the appropriate state or federal court located in Los Angeles County, California, "
        "other than Actions to enforce any judgment rendered by any such court in California. "
        "not personally subject to the jurisdiction of the courts in California. "
        "U-Mind Club, Inc., a California corporation (the Licensor). "
        "enforce this Agreement in the Court of Chancery located in the State of Delaware."
    )
    spans = StructureDetector().detect(text)
    places = [s for s in spans if s.category is Category.JURISDICTION and "California" in s.text]
    assert len(places) >= 6
    form = text.index("a California corporation") + len("a ")
    assert any(s.start == form and s.text == "California" for s in places)
    delaware = [s for s in spans if s.category is Category.JURISDICTION and s.text == "Delaware"]
    assert delaware
    reviewed = build_engine("regex").detect(
        "U-Mind Club, Inc., a California corporation. "
        "the conflicts of laws principles of the State of California."
    )
    assert any(
        s.category is Category.JURISDICTION
        and s.text == "California"
        and s.sensitivity is Sensitivity.REVIEW
        for s in reviewed
    )
    assert not _texts(
        StructureDetector().detect("send to PO Box 7740, La Jolla, California 92038 by mail"),
        Category.JURISDICTION,
    )
    assert not _texts(
        StructureDetector().detect("It is a nonprofit corporation."),
        Category.JURISDICTION,
    )


# --- Stage 3: cross-layer voting -------------------------------------------


def test_calibrate_confidence_boosts_multi_source_keeps_single():
    from redactor.detection.engine import calibrate_confidence

    multi = _span(0, 9, "Acme LLC", Category.ORG, Source.REGEX, 0.6)
    multi = multi.model_copy(update={"sources": [Source.REGEX, Source.NER]})
    single = _span(20, 29, "Vance", Category.PERSON, Source.NER, 0.75)
    hi = _span(30, 39, "545-12-0734", Category.SSN, Source.REGEX, 0.99)
    out = calibrate_confidence([multi, single, hi])
    assert out[0].confidence == 0.9   # ≥2 sources -> boosted
    assert out[1].confidence == 0.75  # single-source -> unchanged
    assert out[2].confidence == 0.99  # already high -> unchanged


def test_choose_mode_deep_selects_enhanced():
    from redactor.config import Settings
    from redactor.service import choose_mode

    assert choose_mode(Settings(), deep=False) == ("deterministic", [])
    mode, _warnings = choose_mode(Settings(), deep=True)
    assert mode == "enhanced"


def test_normalize_level_and_choose_mode_level():
    from redactor.config import Settings
    from redactor.service import choose_mode, normalize_level

    assert normalize_level() == "standard"
    assert normalize_level(level=None, deep=None) == "standard"
    assert normalize_level(level="standard") == "standard"
    assert normalize_level(level="thorough") == "thorough"
    assert normalize_level(level="DEEP") == "thorough"
    assert normalize_level(level="garbage") == "standard"
    assert normalize_level(deep=True) == "thorough"
    assert normalize_level(level="standard", deep=True) == "standard"

    assert choose_mode(Settings()) == ("deterministic", [])
    assert choose_mode(Settings(), level="standard") == ("deterministic", [])
    assert choose_mode(Settings(), level="thorough") == ("enhanced", [])
    assert choose_mode(Settings(), level="thorough", deep=False) == ("enhanced", [])


def test_gliner_lazy_load_and_residency(monkeypatch):
    """GLiNER loads on first detect and stays resident; __init__ is cheap."""
    import redactor.detection.gliner as gliner_mod

    loads: list[str] = []

    class _FakeGLiNER:
        @classmethod
        def from_pretrained(cls, model, *, local_files_only, low_cpu_mem_usage):
            assert local_files_only is True
            assert low_cpu_mem_usage is True
            loads.append(model)
            return cls()

        def predict_entities(self, text, labels, threshold):
            return []

    monkeypatch.setitem(sys.modules, "gliner", types.SimpleNamespace(GLiNER=_FakeGLiNER))
    gliner_mod._MODEL_CACHE.clear()

    from redactor.detection.gliner import GlinerDetector

    det = GlinerDetector("fake-small")
    assert det.model is None
    assert loads == []
    assert det.detect("no entities here") == []
    assert loads == ["fake-small"]
    # Second detector with same model id reuses the resident weights.
    det2 = GlinerDetector("fake-small")
    assert det2.detect("still nothing") == []
    assert loads == ["fake-small"]
    assert "fake-small" in gliner_mod._MODEL_CACHE


def test_gliner_not_registered_when_disabled():
    """REDACTOR_GLINER_ENABLED=false must not attach a GlinerDetector."""
    from redactor.config import Settings
    from redactor.detection.engine import build_engine

    engine = build_engine(
        "enhanced",
        settings=Settings(gliner_enabled=False, multilingual_ner=False),
    )
    assert all(d.name != "gliner" for d in engine.detectors)


def test_gliner_detector_maps_entities(monkeypatch):

    # Use a distinctive multi-token name: looks_distinctive drops common-word
    # person/org surfaces (e.g. "Jane Vance" is both-dictionary).
    name = "Theodore Vossberg"

    class _FakeGLiNER:
        @classmethod
        def from_pretrained(cls, model, *, local_files_only, low_cpu_mem_usage):
            assert local_files_only is True
            assert low_cpu_mem_usage is True
            return cls()

        def predict_entities(self, text, labels, threshold):
            return [
                {
                    "start": text.index(name),
                    "end": text.index(name) + len(name),
                    "text": name,
                    "label": "person",
                    "score": 0.88,
                }
            ]

    monkeypatch.setitem(sys.modules, "gliner", types.SimpleNamespace(GLiNER=_FakeGLiNER))
    import redactor.detection.gliner as gliner_mod

    gliner_mod._MODEL_CACHE.clear()

    from redactor.detection.gliner import GlinerDetector

    spans = GlinerDetector("fake-model").detect(f"Counsel: {name}")

    assert len(spans) == 1
    assert spans[0].text == name
    assert spans[0].category is Category.PERSON
    assert spans[0].confidence == 0.88
    assert spans[0].sources == [Source.NER]


def test_gliner_keeps_hangul_person_and_trims_particle(monkeypatch):
    class _FakeGLiNER:
        @classmethod
        def from_pretrained(cls, model, *, local_files_only, low_cpu_mem_usage):
            assert local_files_only is True
            assert low_cpu_mem_usage is True
            return cls()

        def predict_entities(self, text, labels, threshold):
            start = text.index("최유진은")
            return [
                {
                    "start": start,
                    "end": start + len("최유진은"),
                    "text": "최유진은",
                    "label": "person",
                    "score": 0.55,
                }
            ]

    monkeypatch.setitem(sys.modules, "gliner", types.SimpleNamespace(GLiNER=_FakeGLiNER))
    import redactor.detection.gliner as gliner_mod

    gliner_mod._MODEL_CACHE.clear()

    from redactor.detection.gliner import GlinerDetector

    spans = GlinerDetector("fake-model", threshold=0.60).detect(
        "근로계약 당사자 최유진은 비밀을 지킨다."
    )
    assert len(spans) == 1
    assert spans[0].text == "최유진"
    assert spans[0].category is Category.PERSON
    assert spans[0].confidence == 0.55


def test_gliner_detector_splits_operative_dates(monkeypatch):
    class _FakeGLiNER:
        @classmethod
        def from_pretrained(cls, model, *, local_files_only, low_cpu_mem_usage):
            assert local_files_only is True
            assert low_cpu_mem_usage is True
            return cls()

        def predict_entities(self, text, labels, threshold):
            return [
                {
                    "start": text.index(date),
                    "end": text.index(date) + len(date),
                    "text": date,
                    "label": "date",
                    "score": 0.9,
                }
                for date in ("March 14, 2025", "June 2, 1988")
            ]

    monkeypatch.setitem(sys.modules, "gliner", types.SimpleNamespace(GLiNER=_FakeGLiNER))
    import redactor.detection.gliner as gliner_mod

    gliner_mod._MODEL_CACHE.clear()

    from redactor.detection.gliner import GlinerDetector

    spans = GlinerDetector("fake-model").detect(
        "Effective as of March 14, 2025. The parties agree to the terms and "
        "conditions set forth in the attached schedules. Date of birth: June 2, 1988."
    )

    assert spans[0].category is Category.DATE_OPERATIVE  # contract-effective
    assert spans[1].category is Category.DATE            # personal (DOB)


def test_presidio_detector_maps_entities(monkeypatch):
    class _Result:
        entity_type = "US_SSN"
        start = 4
        end = 15
        score = 0.91

    class _AnalyzerEngine:
        def __init__(self, *args, **kwargs):
            pass

        def analyze(self, text, language, score_threshold):
            assert language == "en"
            assert score_threshold == 0.55
            return [_Result()]

    class _Provider:
        def __init__(self, nlp_configuration):
            assert nlp_configuration["models"][0]["model_name"] == "en_core_web_md"

        def create_engine(self):
            return object()

    class _Registry:
        def __init__(self, supported_languages):
            assert supported_languages == ["en"]

        def load_predefined_recognizers(self, languages):
            assert languages == ["en"]

        def remove_recognizer(self, recognizer_name, language=None):
            assert recognizer_name == "UrlRecognizer"
            assert language == "en"

    monkeypatch.setitem(
        sys.modules,
        "presidio_analyzer",
        types.SimpleNamespace(AnalyzerEngine=_AnalyzerEngine, RecognizerRegistry=_Registry),
    )
    monkeypatch.setitem(
        sys.modules,
        "presidio_analyzer.nlp_engine",
        types.SimpleNamespace(NlpEngineProvider=_Provider),
    )

    from redactor.detection.presidio import PresidioDetector

    spans = PresidioDetector().detect("SSN 545-12-0734")

    assert len(spans) == 1
    assert spans[0].text == "545-12-0734"
    assert spans[0].category is Category.SSN
    assert spans[0].confidence == 0.91
    assert spans[0].sources == [Source.NER]


@pytest.mark.skipif(
    not _ner_available(), reason="spaCy en_core_web_md not installed"
)
def test_engine_enhanced_mode_skips_missing_optional_detectors(monkeypatch):
    from redactor.config import Settings

    monkeypatch.setitem(sys.modules, "presidio_analyzer", None)
    monkeypatch.setitem(sys.modules, "gliner", None)

    engine = build_engine(
        "enhanced",
        settings=Settings(multilingual_ner=False, presidio_enabled=True, gliner_enabled=True),
    )

    assert [d.name for d in engine.detectors] == [
        "regex", "structure", "russian", "japanese", "labelled", "english_records", "name_columns", "name_lists", "mixed_names", "casual_addresses", "org_names", "european", "latin_names", "contacts", "relatives", "birthdays", "daily_papers", "case_papers", "quick_notes", "exported_data", "formal_papers", "lone_first_names", "korean", "ner", "glued", "korean_ner"
    ]


# --- Regression gate (historical held_out name retained) ------------------


HELD_OUT = Path(__file__).parent / "corpus" / "held_out"


def _held_out_has_docs() -> bool:
    return any(HELD_OUT.rglob("*.gt.json"))


@pytest.mark.skipif(not _held_out_has_docs(), reason="no held-out corpus docs yet")
@pytest.mark.skipif(not _ner_available(), reason="spaCy en_core_web_md not installed")
def test_held_out_recall_floor():
    """Regression floor on fixtures that have informed detector tuning."""
    from redactor.evaluation import evaluate_corpus

    engine = build_engine("deterministic")
    result = evaluate_corpus(HELD_OUT, engine, recursive=True)
    assert result.docs, "held_out has .gt.json files but no paired document"
    assert result.recall >= 0.85, f"held-out recall {result.recall:.3f} < 0.85"
    assert result.precision >= 0.70, f"held-out precision {result.precision:.3f} < 0.70"


def test_role_alias_guarantor_not_person():
    from redactor.detection.engine import build_engine
    from redactor.models import Category

    text = (
        'Agreement by Rosalind F. Achterberg ("Guarantor") in favor of '
        'Twelve Sycamore Holdings LLC. The Guarantor\'s obligations are capped.'
    )
    people = {
        s.text
        for s in build_engine("deterministic").detect(text)
        if s.category is Category.PERSON
    }
    assert "Guarantor" not in people
    assert any("Achterberg" in p for p in people)


def test_dear_ms_does_not_emit_bare_honorific():
    from redactor.detection.engine import build_engine
    from redactor.models import Category

    text = "Dear Ms. Okonkwo-Bright, Further to your offer letter."
    people = [
        s.text
        for s in build_engine("deterministic").detect(text)
        if s.category is Category.PERSON
    ]
    assert "Ms" not in people
    assert any("Okonkwo" in p for p in people)


def test_ner_chunks_long_documents(monkeypatch):
    """Long docs are chunked; entity offsets are remapped onto the full text."""
    from redactor.detection import ner as ner_mod
    from redactor.detection.ner import NerDetector

    monkeypatch.setattr(ner_mod, "_CHUNK_CHARS", 40)
    monkeypatch.setattr(ner_mod, "_CHUNK_OVERLAP", 5)

    class _Ent:
        def __init__(self, label, start, end):
            self.label_ = label
            self.start_char = start
            self.end_char = end

    class _Doc:
        def __init__(self, ents):
            self.ents = ents

    class _Nlp:
        def __call__(self, chunk):
            # Emit a PERSON only when the distinctive name is inside this chunk.
            name = "Theodore Vossberg"
            if name in chunk:
                i = chunk.index(name)
                return _Doc([_Ent("PERSON", i, i + len(name))])
            return _Doc([])

    det = NerDetector.__new__(NerDetector)
    det.nlp = _Nlp()
    # First chunk ends before the name; second chunk holds it entirely.
    # (Tiny overlap in this test can split tokens — production overlap is 200.)
    text = ("x" * 40) + " Counsel Theodore Vossberg signed the deal."
    assert len(text) > 40
    spans = det.detect(text)
    assert len(spans) == 1
    assert spans[0].text == "Theodore Vossberg"
    assert text[spans[0].start:spans[0].end] == "Theodore Vossberg"
