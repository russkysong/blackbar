"""People called by one name only, and the words that look like it."""
import pytest

from redactor.detection.engine import build_engine

ENGINE = build_engine("deterministic")


def people(text):
    return [s.text for s in ENGINE.detect(text) if s.category.value == "person"]


@pytest.mark.parametrize("sentence", [
    "{} 선배 연락 바람", "{} 언니한테 전화했어", "{} 대리님 확인요", "{} 과장님께 보고", "{}한테 물어봐", "{} 쌤 오셨어요", "{} 엄마입니다", "{} 어머니께 연락", "@{} 확인 부탁", "{}: 네 알겠습니다",
    "{} 매니저님 안녕하세요", "{} 팀장 휴가", "{}님 확인", "{} 씨 전화",
])
@pytest.mark.parametrize("name", ["준환", "수연", "서연", "도윤", "채희"])
def test_korean(sentence, name):
    assert people(sentence.format(name)) == [name]


def test_a_noun_that_is_a_name_with_an_honorific():
    assert people("지은 대리님 확인요. 희원 과장님께 보고") == ["지은", "희원"]


def test_korean_vocative_and_what_follows():
    assert people("수연아 오늘 뭐해? 수연 퇴근했어?") == ["수연", "수연"]
    assert people("철수야, 밥 먹자") == ["철수"]


@pytest.mark.parametrize("sentence", [
    "{}, привет!", "Привет, {}!", "{} звонила вчера", "Спасибо, {}!", "{}: да, буду", "С уважением, {}", "{}, перезвони мне", "Уважаемая {}!", "Вчера видел, как {} уходит",
])
@pytest.mark.parametrize("name", ["Инна", "Фёдор", "Наташа", "Айгуль"])
def test_russian(sentence, name):
    assert people(sentence.format(name)) == [name]


@pytest.mark.parametrize("sentence", [
    "Hi {}, how are you?", "{} called this morning.", "Dear {},", "Best wishes, {}", "spoke to {} today", "{}: yes will do", "{}'s phone is off", "{} and I went out", "cc {}", "Thanks {}!",
])
@pytest.mark.parametrize("name", ["Naledi", "Norbert", "Vivek", "Siobhan"])
def test_english(sentence, name):
    assert people(sentence.format(name)) == [name]


@pytest.mark.parametrize("text", ["長尾殿", "長尾君、昨日", "長尾君、欠席", "長尾までご連絡ください", "長尾です。よろしくお願いします"])
def test_japanese(text):
    assert people(text) == ["長尾"]


@pytest.mark.parametrize("text", [
    "수정 팀장 지시로 문서를 고쳤다", "지원 대리점 문의", "현재 환자 수", "정상 환자", "정상 환자분 안내", "현재 고객님 대기", "지원 팀장님 공석", "전기 기사님 방문", "영재 학생 선발", "수정: 3쪽 오타", "정원: 20명", "주의: 미끄럼", "일환이랑 관계없이", "문제야 많지", "준비 과장 광고", "유리 기사 구인",
    "Вера в людей помогает", "Любовь к музыке", "Роман был издан в 1990 году", "город Владимир красив", "Темы включают проблемы", "Тема: Re: документы", "Вера: религиозное чувство", "Надежда умирает последней", "Поля заполнены",
    "Ruby is on version 3", "Jenkins will call the hook", "Julia is a language", "Will is a verb", "to May and back", "from Paris to Milan", "with Hope in mind", "by Oracle", "Dear Sir,", "Hi All,", "Thanks Team!", "Note: see below", "Monday was off",
    "千葉までご連絡", "赤ちゃんが泣く", "お兄ちゃんと遊ぶ", "樹は高い", "葵が咲く", "翼を広げる", "福島です。",
])
def test_words_that_are_no_one(text):
    assert people(text) == []


@pytest.mark.parametrize("text, name", [("I spoke to\nEugenia today", "Eugenia"), ("Фёдор\nвчера заболел", "Фёдор"), ("시우\n아빠가 데리러 옴", "시우")])
def test_a_line_break_beside_the_name(text, name):
    assert people(text) == [name]
