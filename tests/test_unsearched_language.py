"""Text in a language the detectors do not search is announced, never passed over in silence."""
import io

import docx
import fitz
import pytest

from redactor import service
from redactor.detection.unsearched import unsearched_languages, unsearched_note
from redactor.session.store import SessionStore

CHINESE = "患者李晓梅，电话13812345678，请联系她的医生。\n双方应当对合同内容保密，不得让第三方知悉。"


@pytest.mark.parametrize("text, expected", [
    (CHINESE, ["Chinese"]),
    ("הסכם זה נערך בין הצדדים בתל אביב", ["Hebrew"]),
    ("تم توقيع هذا العقد بين الطرفين", ["Arabic"]),
    ("契約書 甲乙 東京都千代田区丸の内\n損害賠償責任 契約解除条項 秘密保持義務 準拠法 電話番号 銀行口座", []),
    ("大韓民國 契約書 損害賠償 責任條項 契約金額 發注者 受注者 住所 姓名 電話番號", []),
    ("The angles α, β and Ω, and 5 μm. Договор подписан. 계약서에 서명했다.", []),
])
def test_only_writing_that_is_not_searched_is_named(text, expected):
    assert unsearched_languages(text) == expected


def test_the_note_names_every_language():
    note = unsearched_note(CHINESE + "\nהסכם זה נערך בין הצדדים בתל אביב")
    assert "Chinese and Hebrew" in note
    assert unsearched_note("An ordinary English page.") is None


def _word():
    out, doc = io.BytesIO(), docx.Document()
    for line in CHINESE.splitlines():
        doc.add_paragraph(line)
    doc.save(out)
    return out.getvalue()


def _pdf():
    with fitz.open() as doc:
        for i, line in enumerate(CHINESE.splitlines()):
            page = doc[0] if len(doc) else doc.new_page()
            page.insert_text((40, 60 + 30 * i), line, fontname="china-s", fontsize=12)
        return doc.tobytes()


@pytest.mark.parametrize("name, content", [("a.docx", _word), ("a.pdf", _pdf)])
def test_the_review_screen_gets_the_note(tmp_path, name, content):
    store = SessionStore(tmp_path / "sessions")
    doc_id = store.create_document(name, content())
    service.run_detection(store, doc_id, mode="deterministic")
    assert any("Chinese text" in w for w in store.load(doc_id).detection.warnings)
