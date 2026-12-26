"""Everyday words that stood where a name could, and the names beside them."""
import pytest

from redactor.detection.engine import build_engine

ENGINE = build_engine("deterministic")


def people(text):
    return [s.text for s in ENGINE.detect(text) if s.category.value == "person"]


@pytest.mark.parametrize("text, names", [
    ("신재혁 환자 바이탈 체크. 기록 확인 바랍니다.", ["신재혁"]),
    ("채종혁: 채종혁 담당자 확인요. 메일로도 확인 요청 보냈음.", ["채종혁", "채종혁"]),
    ("주차된 차량의 차주인 이승재 씨에게 연락을 시도했다.", ["이승재"]),
    ("이하준: 하준아 뭐해\n일하준 아냐 이하준!! 정신차려봐", ["이하준", "하준아", "이하준"]),
    ("С уважением,\nАдминистратор\nООО «Вектор»", []),
    ("С уважением,\nЦой Вилена", ["Цой Вилена"]),
    ("이지현: 확인했어?\n김재은: 어 지현이 지금 보고있대", ["이지현", "김재은", "지현"]),
    ("【本人確認用】\n仲川敏夫 氏\n生年月日：1979年9月23日", ["仲川敏夫"]),
    ("本人確認用\n佐藤敏夫 氏\n電話", ["佐藤敏夫"]),
    ("姓名：王建国\n出生日期：1979年9月23日\n电话号码", []),
    ("成都市人民政府公告\n關於電話號碼變更", []),
    ("성명: 백 창 현\n백 창현 님 귀하. 백창현은 동의한다.", ["백 창 현", "백 창현", "백창현"]),
])
def test_only_the_names_are_marked(text, names):
    assert people(text) == names


def test_a_birthday_straight_after_a_russian_name():
    text = "Пациент Зайцев Иван Иванович, 14.06.1983. Состояние стабильное."
    assert "14.06.1983" in [s.text for s in ENGINE.detect(text) if s.category.value == "date"]


ROLES = [
    ("유언자 수증자 증여자 매도인 매수인 임차인 임대인 전차인 채권자 채무자 보증인 상속인 피상속인 원고 피고 참가인 신청인 피신청인 청구인 피청구인 항소인 상고인 고소인 고발인 피의자 피고인 피해자 참고인 목격자 신고자 제보자 의뢰인 수임인 위임인 대리인 후견인 피후견인 친권자 양육자 수급자 부양자 세대주 세대원 동거인 거주자 입주자 분양자 시공자 발주자 수주자 하도급인 도급인 수급인 용역자 근로자 사용자 노무자 파견자 수습생 인턴 아르바이트생 퇴사자 입사자 지원자 응시자 합격자 수험생 재학생 졸업생 휴학생 전학생 가해학생 피해학생 담임교사 보호자 간병인 요양보호사 간호조무사 물리치료사 방사선사 임상병리사 약사 한의사 치과의사 수의사 환자 내원객 투숙객 탑승객 승무원 기관사 운전자 동승자 보행자 견주 차주 건물주 점주 가맹점주 예금주 계약자 피보험자 수익자 설계사 심사역 손해사정사 감정평가사 법무사 세무사 회계사 노무사 변리사 관세사 공증인 집행관 조정위원 배심원 통역인 번역인 속기사",
     ("{}는 다음 사항을 확인한다.", "{} 서명", "{} 연락 요망")),
    ("遺言者 受遺者 相続人 被相続人 賃貸人 賃借人 売主 買主 貸主 借主 債権者 債務者 保証人 連帯保証人 申請人 申立人 相手方 原告 被告 被告人 被疑者 被害者 目撃者 通報者 依頼人 代理人 後見人 世帯主 同居人 入居者 契約者 被保険者 受取人 患者 看護師 介護士 薬剤師 運転手 同乗者 歩行者 担任 教頭 校長 児童 生徒 学生 保護者 応募者 内定者 退職者 派遣社員 司法書士 行政書士 税理士 弁理士 公証人 調停委員 通訳人",
     ("{}は次の事項を確認します。", "{}署名", "{}へ連絡してください。")),
    ("завещатель наследник арендатор арендодатель продавец покупатель заявитель истец ответчик потерпевший свидетель подозреваемый обвиняемый доверитель опекун заёмщик кредитор поручитель пациент водитель пассажир страхователь работник работодатель нотариус адвокат",
     ("{} подтверждает следующее.", "{} подпись")),
    ("Testator Legatee Tenant Landlord Lessor Lessee Buyer Seller Claimant Defendant Respondent Appellant Applicant Witness Executor Guardian Trustee Beneficiary Borrower Lender Guarantor Patient Driver Passenger Policyholder Employee Employer Contractor Notary Solicitor Barrister",
     ("The {} confirms the following.", "{} signature")),
]


@pytest.mark.parametrize("words, sentences", ROLES)
def test_roles_name_no_one(words, sentences):
    marked = [(word, sentence, found) for word in words.split() for sentence in sentences
              if (found := people(sentence.format(word[0].upper() + word[1:])))]
    assert marked == []


def test_a_name_beside_the_role_is_still_found():
    assert people("유언자 편가온 서명") == ["편가온"]
    assert people("노무자 노무진 연락 요망") == ["노무진"]


@pytest.mark.parametrize("text, names", [
    ("서연님 확인 부탁드립니다.", ["서연"]),
    ("도윤 님께 전달했습니다.", ["도윤"]),
    ("@민지 님이 확인해 주셔야 합니다", ["민지"]),
    ("하나님께 기도합니다", []),
    ("하늘님 은혜", []),
    ("고객 님이 문의", []),
    ("기사 님께 전달", []),
    ("약사님 상담", []),
    ("담당자한테 다시 확인 필요(Confirm).", []),
    ("신고지점: 제주시 연북로 12", []),
    ("Rahul, pls check the van.", ["Rahul"]),
    ("Hi Rahul, can you call me", ["Rahul"]),
    ("Thanks Rahul!", ["Rahul"]),
    ("Team, please check the van.", []),
    ("Thanks Everyone!", []),
])
def test_the_person_spoken_to(text, names):
    assert people(text) == names


def test_a_half_read_phrase_is_no_firm():
    assert [s.text for s in ENGINE.detect("아이디와 연동된 IP 추적 및 우리은행 확인") if s.category.value == "org"] == ["우리은행"]


@pytest.mark.parametrize("text", ["확인 부탁드려요. 그리고 학생이 제출한 자료", "(메모 작성자: 행정실)", "담당자: 관리실"])
def test_joining_words_and_offices(text):
    assert [s.text for s in ENGINE.detect(text)] == []


def test_a_policy_number_after_its_holder():
    assert "6627 6586 9759 2437" in [s.text for s in ENGINE.detect("Полис пациента: 6627 6586 9759 2437. Макаров Иван")]
