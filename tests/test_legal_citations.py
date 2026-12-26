"""Matter-ID legal-citation detection: docket/case numbers are sensitive;
public reporter/statute citations are public law and must NOT be flagged."""

from redactor.detection.engine import build_engine


def _detect(text: str) -> str:
    # "regex" tier = patterns + structure, no spaCy — fast and deterministic.
    return " ".join(s.text for s in build_engine("regex").detect(text))


def test_labeled_docket_and_case_numbers_detected():
    found = _detect("This dispute, Case No. 2024-1234, and Matter No. ABC-9981 are pending.")
    assert "2024-1234" in found
    assert "ABC-9981" in found


def test_bare_federal_docket_detected():
    found = _detect("Filed as 1:21-cv-04567 and later 22-cr-119 in the district court.")
    assert "21-cv-04567" in found
    assert "22-cr-119" in found


def test_public_citations_not_flagged():
    # Reporter + statute citations are public law, not matter-identifying.
    found = _detect("See Roe v. Wade, 410 U.S. 113 (1973); 17 U.S.C. § 101; 123 F.3d 456.")
    assert "410 U.S. 113" not in found
    assert "17 U.S.C" not in found
    assert "F.3d" not in found


def test_iso_date_not_confused_for_docket():
    # A hyphenated date must not match the federal-docket rule (no court-type code).
    found = _detect("Dated 2021-01-15 and 12-08-2024.")
    assert "2021-01-15-" not in found  # not swept into a docket
