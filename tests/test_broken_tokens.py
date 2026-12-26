"""E-mails, links, wallets and keys broken in the middle by a narrow column."""
import textwrap

import pytest

from redactor.detection.broken_tokens import broken_tokens
from redactor.detection.engine import build_engine

ENGINE = build_engine("deterministic")
VALUES = (
    "penhaligon.r@northfield-clinic.example", "gaon.pyeon1987@mail.example.kr", "bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq",
    "0x52908400098527886E0F7030069857D2E4169EE7", "https://www.linkedin.com/in/siobhan-kearney-4471",
    "gh" + "p_" + "1a2B3c4D5e6F7g8H9i0J1k2L3m4N5o6P7q8R", "GB29NWBK60161331926819", "356938035643809",
    "5330916273GBR8402075F3101019K447<<<<<<<<<<06",
)


@pytest.mark.parametrize("width", [12, 16, 20, 24, 30])
@pytest.mark.parametrize("value", VALUES)
def test_a_long_detail_broken_by_the_column_is_marked_whole(value, width):
    for frame in ("Contact: {} thanks.", "Sent to the address {} for the record", "보낸 곳 {} 확인 바랍니다"):
        text = "\n".join(textwrap.wrap(frame.format(value), width, break_long_words=True, break_on_hyphens=False))
        marked = "".join(sorted_text(text))
        assert value in marked, text


def sorted_text(text):
    covered = {i for s in ENGINE.detect(text) for i in range(s.start, s.end)}
    return [c for i, c in enumerate(text) if i in covered and c != "\n"]


@pytest.mark.parametrize("text", [
    "Contact:\n\nhttps://example.org/a/b-1", "kearney.s\n\n71@example.com", "write to\nkearney@example.com", "kearney@example.com\nplease reply", "see https://example.org/\nwhere it says so in the text",
    "internationalization\nconfiguration2", "version 12345678\n9012345", "a long line of words\nand another one",
])
def test_whole_tokens_are_not_joined_to_the_next_word(text):
    assert [text[a:b] for a, b, _ in broken_tokens(text)] == []
