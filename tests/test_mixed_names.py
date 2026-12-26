"""Names written in the script or word order of another language."""
import pytest

from redactor.detection.engine import build_engine

ENGINE = build_engine("deterministic")


@pytest.mark.parametrize("text, values", [
    ("Attendees: 김서윤 (Seoyun Kim), 高橋 健, Пётр Лавров, Maria Oyelaran", ["김서윤", "Seoyun Kim", "高橋 健", "Пётр Лавров", "Maria Oyelaran"]),
    ("Mr. 박도현 will meet Ms. 田中 on Friday.", ["박도현", "田中"]),
    ("담당자 John Achterberg에게 문의하세요.", ["John Achterberg"]),
    ("고객 Nguyen Thi Lan 님이 신청했습니다.", ["Nguyen Thi Lan"]),
    ("担当：Emily Watanabe様", ["Emily Watanabe"]),
    ("ご担当の Kim Minji 様へ", ["Kim Minji"]),
    ("金 民俊様にご連絡ください。", ["金 民俊"]),
    ("Договор с г-ном Kim Jaeho подписан.", ["Kim Jaeho"]),
    ("Клиент: Танака Хироси, тел. +81 90-1234-5678", ["Танака Хироси", "+81 90-1234-5678"]),
    ("계약자 왕샤오밍(王小明)은 서명했다.", ["왕샤오밍", "王小明"]),
    ("수신: 스즈키 이치로 부장", ["스즈키 이치로"]),
    ("응우옌 반 남 씨가 입사했다.", ["응우옌 반 남"]),
    ("キム・ミンジさんが来社。", ["キム・ミンジ"]),
    ("マリア・サントスは契約した。", ["マリア・サントス"]),
    ("ジョン・スミス氏の住所", ["ジョン・スミス"]),
    ("Contact: Park, Min-jun <minjun.park@example.com>", ["Park, Min-jun", "minjun.park@example.com"]),
    ("cc: Lee J.H.; Choi S.Y.", ["Lee J.H.", "Choi S.Y."]),
    ("이름(영문): HONG GIL DONG", ["HONG GIL DONG"]),
    ("氏名（ローマ字）：TANAKA HANAKO", ["TANAKA HANAKO"]),
    ("Имя латиницей: IVANOV PETR", ["IVANOV PETR"]),
    ("Passport name: KIM/SEOYUN MS", ["KIM/SEOYUN"]),
    ("Signed: 이하늘 / Haneul Lee", ["이하늘", "Haneul Lee"]),
    ("대표이사 Michael 최", ["Michael 최"]),
    ("Доставка для Ким Мин Су, ул. Ленина, д. 5, кв. 12", ["Ким Мин Су", "ул. Ленина, д. 5, кв. 12"]),
    ("베트남 국적의 쩐 티 흐엉은 근로자다.", ["쩐 티 흐엉"]),
    ("张伟님, 안녕하세요", ["张伟"]),
    ("王 美麗さんの電話は090-8765-4321です", ["王 美麗", "090-8765-4321"]),
    ("Dear Dr. Müller-Lüdenscheidt,", ["Müller-Lüdenscheidt"]),
    ("Señora Íñiguez Ordóñez firmó.", ["Íñiguez Ordóñez"]),
    ("사단장 알렉산드르 페트로프가 방문했다.", ["알렉산드르 페트로프"]),
])
def test_found(text, values):
    covered = {i for s in ENGINE.detect(text) for i in range(s.start, s.end)}
    for value in values:
        at = text.index(value)
        assert {at + i for i, c in enumerate(value) if c.isalnum()} <= covered, value


@pytest.mark.parametrize("text", [
    "우리 회사 씨. 장 마감 후 주가. 주 5일 근무. 우 수 사원 표창. 허 가 대표. 마 지막 날. 리 스 계약. 장 기 근속 사원. 주 요 이사.",
    "고객 주 요 정보. 환자 우 선 진료. 대표 장 소. 이름 존 재. 담당 마 감. 이반 학생들. 존 경하는 대표.",
    "Клиент: Сбербанк России. Заказчик: Северный Причал. Получатель: Отдел Кадров. Клиент: Физическое Лицо.",
    "東京님. 中国 씨. Dr. 佐藤クリニック. Mr. 東京.",
    "Name (required): First Last. Name (English): Please Print. 이름(영문): N/A",
    "マリア・ホテルに泊まる。コンピュータ・ソフトウェア。レ・ミゼラブルを観た。イ・ロ・ハの順。サービス・センター。",
    "Лимонный Пирог. Ли Вы. Сон Разума. Ли это правда. Сон Василия. Хан Соло.",
])
def test_left_alone(text):
    assert [s.text for s in ENGINE.detect(text) if s.category.value == "person"] == []
