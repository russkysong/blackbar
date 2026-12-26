"""Unit tests for Hangul proof text-layer usability."""

from pathlib import Path

import fitz

from redactor.office.convert import proof_hangul_text_layer_leaks


def _blank_pdf(path: Path) -> None:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((50, 72), "No Hangul here.")
    doc.save(path)
    doc.close()


def _hangul_pdf(path: Path) -> None:
    fonts = (
        "/System/Library/Fonts/Supplemental/AppleGothic.ttf",
        "/System/Library/Fonts/AppleSDGothicNeo.ttc",
    )
    fontfile = next((f for f in fonts if Path(f).is_file()), None)
    doc = fitz.open()
    page = doc.new_page()
    if fontfile:
        page.insert_font(fontname="ko", fontfile=fontfile)
        page.insert_text((50, 72), "비밀유지 조항과 용역 조건은 공개한다.", fontname="ko")
    else:
        page.insert_text((50, 72), "fallback latin only")
    doc.save(path)
    doc.close()


def test_proof_hangul_layer_flags_empty_extractable_hangul(tmp_path: Path):
    proof = tmp_path / "empty.pdf"
    _blank_pdf(proof)
    native = "비밀유지 조항과 용역 조건은 공개한다. 한빛은 카터와 계약한다."
    leaks = proof_hangul_text_layer_leaks(native, proof, accepted=["한빛", "카터"])
    assert leaks
    assert "text-layer unusable" in leaks[0]


def test_proof_hangul_layer_ok_when_negatives_extractable(tmp_path: Path):
    proof = tmp_path / "ok.pdf"
    _hangul_pdf(proof)
    if "가" not in "".join(p.get_text() for p in fitz.open(proof)):
        return  # no Korean font in CI — blank path already covered above
    native = "비밀유지 조항과 용역 조건은 공개한다. 한빛은 카터와 계약한다."
    leaks = proof_hangul_text_layer_leaks(native, proof, accepted=["한빛", "카터"])
    assert leaks == []
