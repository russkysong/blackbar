"""Hurried notes: a surname with a title, lowercase names, and the words that only look like them."""
import pytest

from redactor.detection.engine import build_engine
from redactor.detection.quick_notes import QuickNoteDetector

ENGINE = build_engine("deterministic")


@pytest.mark.parametrize("text, names", [
    ("김대리 오늘 반차. 박부장 결재 대기", ["김대리", "박부장"]), ("한과장 양대리 자리 비움", ["한과장", "양대리"]), ("표대리한테 전달. 국부장님께 보고", ["표대리", "국부장"]),
    ("이부장님은 외근", ["이부장"]), ("tamsin orwell rang about her son", ["tamsin orwell"]), ("звонила журба лада, просила перезвонить", ["журба лада"]),
])
def test_names_in_hurried_notes(text, names):
    assert [s.text for s in ENGINE.detect(text) if s.category.value == "person"] == names


@pytest.mark.parametrize("text", ["주차장 이용 안내", "고소장을 제출했다", "지부장 회의", "본부장 결재", "부원장 인사", "가부장적 사고", "정차장에서 대기", "회사원입니다", "운전기사 모집", "전기사업", "우리 대표", "각 부장은 보고한다", "신임 과장 임명", "전 대표이사", "주사원 명단", "이대로 진행", "한대 더", "장대표단", "이사장 선출", "여기사 진정", "조선생님들", "선생님께 문의", "담당 과장님", "팀장 이상", "방대한 자료", "연차장 결재", "총대리점", "하차장 이동", "공사장 출입", "공장장 지시", "세차장 운영", "연구소장 공지", "기소장 사본", "상소장 접수", "항소장 제출", "소장 접수", "명함 대표번호", "인사부장 결재", "영업이사 회의", "표대리점", "국대표 선발", "김치 대표 상품"])
def test_words_that_look_like_a_surname_and_title(text):
    assert [s.text for s in ENGINE.detect(text) if s.category.value == "person"] == []


@pytest.mark.parametrize("text", [
    "grace period ends", "mark this called function", "the hope then called", "written by A Company", "approved by B Team on Monday", "звонила мама вчера", "просил помощи снова",
    "the 12 long road ahead", "3 way split", "version 1234-5678",
])
def test_ordinary_phrases(text):
    assert [s.text for s in QuickNoteDetector().detect(text)] == []


@pytest.mark.parametrize("text, names", [
    ("강건에게 전달할 사항\n강건(강건)한테 메일 보내기. 강건 확인 요청.", ["강건"] * 4),
    ("- 한결 담당자 연락처 확인\n- 한결 연락 필수", ["한결", "한결"]),
    ("강수하 배송 건은 완료. 강수하 배송은 내일", ["강수하", "강수하"]),
    ("昨日より入院。岡田 佳代看護師より引き継ぎ。", ["岡田 佳代"]),
])
def test_names_that_are_also_words(text, names):
    assert [s.text for s in ENGINE.detect(text) if s.category.value == "person"] == names


@pytest.mark.parametrize("text", [
    "날씨가 한결 좋아졌다", "강건한 체력", "주민에게 안내문 배부", "국민에게 드리는 글", "임원에게 보고", "전산 담당자", "공산 담당", "정원 담당자", "이수하 는 과정", "우수하 게 마침", "東京 特別様式",
])
def test_the_same_words_as_words(text):
    assert [s.text for s in ENGINE.detect(text) if s.category.value == "person"] == []


def test_insured_numbers_in_prose():
    text = "保険番号（insured）は15703544で間違いありませんか？\n20850140（青葉物流株式会社）\n20240512（日）"
    assert [s.text for s in QuickNoteDetector().detect(text) if s.category.value == "id"] == ["15703544", "20850140"]
