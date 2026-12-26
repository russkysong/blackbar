"""Accepted text must not survive because a line break, hyphen or spacing hides it."""
import fitz
import pytest
from docx import Document

from redactor import service
from redactor.config import get_settings
from redactor.detection.broken import find_broken_occurrences
from redactor.docx.document import DocxDocument
from redactor.models import ProposalStatus
from redactor.session.store import SessionStore

FONT = "korea"


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("REDACTOR_PSEUDONYMS_PATH", str(tmp_path / "vault.json"))
    monkeypatch.setenv("REDACTOR_PROOF_BACKENDS", "native")
    get_settings.cache_clear()
    yield SessionStore(tmp_path / "sessions")
    get_settings.cache_clear()


def add_pdf(store, tmp_path, lines):
    path = tmp_path / "source.pdf"
    with fitz.open() as doc:
        page = doc.new_page()
        for i, line in enumerate([*lines, "This invented page has enough ordinary text to count as digital."]):
            page.insert_text((60, 90 + 22 * i), line, fontname=FONT, fontsize=12)
        doc.save(path)
    return store.create_document(path.name, path.read_bytes())


def add_docx(store, tmp_path, *paragraphs):
    path = tmp_path / "source.docx"
    doc = Document()
    for text in paragraphs:
        doc.add_paragraph(text)
    doc.save(path)
    return store.create_document(path.name, path.read_bytes())


def letters(text):
    return "".join(ch for ch in text if ch.isalnum())


BROKEN = [
    ("설윤재", ["담당 이사는 설윤재 씨이다.", "기술 담당자는 설윤", "재이다."]),
    ("설윤재", ["담당 이사는 설윤재 씨이다.", "성 명 : 설 윤 재 (인)"]),
    ("870419-2130451", ["번호 870419-2130451 확인", "주민등록번호는 870419-21", "30451이다."]),
    ("sohee@hanbitnuri.example", ["메일 sohee@hanbitnuri.example 참고", "주소는 sohee@hanbit", "nuri.example 이다."]),
    ("온달캐피탈", ["채권자 온달캐피탈 귀중", "본 계약의 채권자는 온달캐", "피탈이다."]),
    ("설윤재", ["담당 이사는 설윤재 이다.", "기술 담당자 설윤재씨는 참석하였다."]),
    ("설윤재", ["담당 이사는 설윤재 이다.", "대표이사설윤재는 참석하였다."]),
    ("Tiberius Lockwood", ["The director is Tiberius Lockwood.", "Please ask Tiberius Lock-", "wood about it."]),
]


@pytest.mark.parametrize("mode", ["box", "label", "replace"])
@pytest.mark.parametrize("term,lines", BROKEN)
def test_find_and_redact_removes_the_broken_copy_from_a_pdf(store, tmp_path, term, lines, mode):
    doc_id = add_pdf(store, tmp_path, lines)
    stand_in = "ABC" if mode == "replace" else None  # short enough for every gap
    assert len(service.redact_text_everywhere(store, doc_id, term, stand_in)) == 2
    out, _, result = service.export_document(store, doc_id, mode=mode)
    assert result.safe
    with fitz.open(out) as doc:
        assert letters(term) not in letters(doc[0].get_text())


@pytest.mark.parametrize("term,lines", BROKEN[:2] + BROKEN[-1:])
def test_find_and_redact_removes_the_broken_copy_from_a_word_file(store, tmp_path, term, lines):
    doc_id = add_docx(store, tmp_path, lines[0], "\n".join(lines[1:]))
    assert len(service.redact_text_everywhere(store, doc_id, term)) == 2
    service.export_document(store, doc_id)
    assert letters(term) not in letters(DocxDocument(store.censored_office(doc_id, "docx")).text)


@pytest.mark.parametrize("add", [add_pdf, lambda s, t, lines: add_docx(s, t, lines[0], "\n".join(lines[1:]))])
def test_a_broken_copy_nobody_reviewed_stops_the_export(store, tmp_path, add):
    doc_id = add(store, tmp_path, BROKEN[0][1])
    service.redact_text_everywhere(store, doc_id, "설윤재")
    state = store.load(doc_id)
    state.proposals = state.proposals[:1]
    store.save(doc_id, state)
    for code in ("unreviewed_text", "review_incomplete"):  # refusing again adds nothing
        with pytest.raises(service.ExportRefused) as refused:
            service.export_document(store, doc_id, require_all_reviewed=True)
        assert refused.value.code == code
    state = store.load(doc_id)
    assert [p.status for p in state.proposals] == [ProposalStatus.ACCEPTED, ProposalStatus.PROPOSED]
    state.proposals[1].status = ProposalStatus.REJECTED
    store.save(doc_id, state)
    assert service.export_document(store, doc_id)[2].safe


def test_a_broken_copy_gets_the_same_label(store, tmp_path):
    doc_id = add_pdf(store, tmp_path, BROKEN[0][1])
    service.redact_text_everywhere(store, doc_id, "설윤재")
    assert len(set(service.build_alias_map(store.load(doc_id)).values())) == 1


@pytest.mark.parametrize("text,term", [
    ("담당 설윤\n재이다", "설윤재"), ("성명: 설 윤 재 (인)", "설윤재"), ("설  윤  재님", "설윤재"),
    ("870419-21\n30451이다", "870419-2130451"), ("Lock-\nwood", "Lockwood"),
    ("L o c k w o o d", "Lockwood"), ("온달 캐피탈은", "온달캐피탈"), ("온달캐피탈", "온달 캐피탈"),
    ("설윤재님께", "설윤재"), ("설윤재로부터", "설윤재"), ("설윤재팀장", "설윤재"), ("팀장설윤재", "설윤재"),
    ("성명: 최 천 (인)", "최천"), ("8704192130451", "870419-2130451"),
])
def test_broken_forms_are_found(text, term):
    assert find_broken_occurrences(text, term)


@pytest.mark.parametrize("text,term", [
    ("all for all of us", "Forall"), ("건설 윤재석", "설윤재"), ("한 일이 없다", "한일"),
    ("Ann\nual report", "Annua"), ("12\n34", "1234"), ("1, 2, 3, 4, 5, 6", "123456"),
    ("설윤\f재", "설윤재"), ("먼설윤재", "설윤재"), ("설윤재석", "설윤재"), ("온달씨", "온달"), ("Lockwood", "Lockwood"), ("Lockwoods", "Lockwood"),
])
def test_ordinary_text_is_not_a_broken_form(text, term):
    assert find_broken_occurrences(text, term) == []


def test_strict_count_catches_text_an_export_failed_to_remove():
    from redactor.survivors import extra_copies

    source = "대표 설윤재, 담당 설윤\n재이다"
    start = source.index("설윤\n재")
    kept = [(3, 6), (start, start + 4)]
    assert extra_copies(source, kept, "대표 X, 담당 설윤\n재이다", ["설윤재"]) == ["설윤재"]
    assert extra_copies(source, kept, "대표 X, 담당 X이다", ["설윤재"]) == []
