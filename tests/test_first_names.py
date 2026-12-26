"""A person named in full is marked again where only the first name stands."""
import pytest

from redactor.detection.engine import build_engine

ENGINE = build_engine("deterministic")


@pytest.mark.parametrize("text, name", [
    ("Client: Siobhan Kearney\nSiobhan rang about the invoice.", "Siobhan"),
    ("Client: Oluwaseun Adebayo-Clarke\nWe met on Friday and oluwaseun agreed.", "oluwaseun"),
    ("Tenant: Tamsin Orwell\nDear Tamsin, thank you.", "Tamsin"),
    ("담당자: 남궁세아\n확인 후 세아가 서명했다.", "세아"),
    ("담당자: 남궁세아\n남궁 과장에게 전달했다.", "남궁"),
    ("성명: 김세아\n세아는 내일 온다.", "세아"),
    ("患者：渡辺 美咲\n昨日の件で渡辺美咲が来ました。", "渡辺美咲"),
])
def test_later_mentions(text, name):
    at = text.rindex(name)
    covered = {i for s in ENGINE.detect(text) for i in range(s.start, s.end)}
    assert set(range(at, at + len(name))) <= covered


@pytest.mark.parametrize("text, word", [
    ("Client: Jordan Kearney\nThe goods travel through Jordan by road.", "Jordan by"),
    ("Client: Siobhan Kearney\nThe Siobhan Fisher Trust is separate.", "Siobhan Fisher"),
    ("Client: Grace Kearney\nThe grace period is ten days.", "grace"),
    ("성명: 김수정\n계약서 수정은 금지된다.", "수정"),
    ("성명: 박지원\n지원은 다음 달에 시작된다.", "지원"),
    ("성명: 이정상\n검사 결과는 정상이 아니다.", "정상"),
])
def test_ordinary_words_are_not_the_person(text, word):
    at = text.rindex(word)
    assert not any(s.start <= at < s.end and "propagation" in [x.value for x in s.sources] for s in ENGINE.detect(text))
