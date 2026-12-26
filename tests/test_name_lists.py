"""Names where the layout says who stands there, and the same layouts naming nobody."""
import time

import pytest

from redactor.detection.name_lists import NameListDetector


@pytest.fixture(scope="module")
def engine():
    from redactor.detection.engine import build_engine

    return build_engine("deterministic")


FOUND = [
    ("Attendees:\n- Thandiwe Mokoena\n- Bjarne Skúlason\n- Xiadani Quispe\n\nApologies: Oona Pellinen",["Thandiwe Mokoena","Bjarne Skúlason","Xiadani Quispe","Oona Pellinen"]),
    ("Present: Thandiwe Mokoena, Bjarne Skúlason and Xiadani Quispe.",["Thandiwe Mokoena","Bjarne Skúlason","Xiadani Quispe"]),
    ("참석자\n1. 편소이\n2. 제갈윤\n3. 뇌만근\n\n불참: 남궁솔, 독고준",["편소이","제갈윤","뇌만근","남궁솔","독고준"]),
    ("참석: 편소이, 제갈윤, 뇌만근 (총 3명)",["편소이","제갈윤","뇌만근"]),
    ("出席者\n・勅使河原 蒼\n・小鳥遊 凪\n・月見里環\n欠席:四月一日 圭",["勅使河原 蒼","小鳥遊 凪","月見里環","四月一日 圭"]),
    ("Присутствовали:\n1. Цой Вилена\n2. Ким Радмила\n3. Шульга Эмма",["Цой Вилена","Ким Радмила","Шульга Эмма"]),
    ("From: Thandiwe Mokoena <tm@corvane.example>\nTo: Bjarne Skúlason; Xiadani Quispe\nCc: Oona Pellinen\nSubject: Rota",["Thandiwe Mokoena","Bjarne Skúlason","Xiadani Quispe","Oona Pellinen"]),
    ("보낸사람: 편소이\n받는사람: 뇌만근; 제갈윤\n참조: 남궁솔\n제목: 일정",["편소이","뇌만근","제갈윤","남궁솔"]),
    ("Kind regards,\n\nThandiwe Mokoena\nHead of Payroll",["Thandiwe Mokoena"]),
    ("Many thanks\nBjarne",["Bjarne"]),
    ("감사합니다.\n편소이 드림",["편소이"]),
    ("감사합니다.\n\n뇌만근\n물류팀 대리",["뇌만근"]),
    ("よろしくお願いいたします。\n\n小鳥遊 凪\n営業部",["小鳥遊 凪"]),
    ("С уважением,\nЦой Вилена\nбухгалтер",["Цой Вилена"]),
    ("[14:02] Thandiwe: did you see it?\n[14:03] Bjarne: yes\n[14:05] Thandiwe: ok",["Thandiwe","Bjarne"]),
    ("[오후 2:02] 편소이: 보셨어요?\n[오후 2:03] 뇌만근: 네",["편소이","뇌만근"]),
    ("14:02 小鳥遊: 見ましたか\n14:03 勅使河原: はい",["小鳥遊","勅使河原"]),
    ("Signed: Thandiwe Mokoena\nWitnessed by Bjarne Skúlason",["Thandiwe Mokoena","Bjarne Skúlason"]),
    ("작성: 편소이 / 검토: 제갈윤 / 승인: 뇌만근",["편소이","제갈윤","뇌만근"]),
    ("作成:小鳥遊 / 確認:勅使河原 / 承認:月見里",["小鳥遊","勅使河原","月見里"]),
    ("Prepared by Oona Pellinen, reviewed by Xiadani Quispe, approved by B. Skúlason.",["Oona Pellinen","Xiadani Quispe","B. Skúlason"]),
    ("Исполнитель: Цой В.А.\nПроверил: Ким Р.\nУтвердил Шульга Э.М.",["Цой В.А.","Ким Р.","Шульга Э.М."]),
]


@pytest.mark.parametrize("text, names", FOUND)
def test_names_in_lists_sign_offs_and_chats(engine, text, names):
    covered = {i for s in engine.detect(text) for i in range(s.start, s.end)}
    missed = [n for n in names if not set(range(text.index(n), text.index(n) + len(n.rstrip(".")))) <= covered]
    assert missed == []


@pytest.mark.parametrize("text", [
    "참석자\n1. 안건 설명\n2. 예산 논의\n3. 질의응답",
    "작성: 완료 / 검토: 진행중 / 승인: 대기중",
    "확인: 이상 없음. 처리: 정상 처리됨. 접수: 오전 10시",
    "감사합니다.\n고객지원센터\n전화 1588-0000",
    "감사합니다.\n오시는 길",
    "Thank you.\nPage 2",
    "Best regards\nCustomer Services",
    "Thanks\nPlease see below",
    "[10:00] Opening: welcome\n[10:15] Coffee: foyer\n[11:00] Keynote: main hall",
    "09:00 회의: 대회의실\n10:00 교육: 강당\n11:00 점검: 옥상",
    "09:00 朝礼: 会議室\n10:00 点検: 屋上",
    "作成:総務部 / 確認:済 / 承認:未",
    "宛先:各位 差出人:人事部",
    "Present: value, worth and cost",
    "Участники: Россия, Китай и Индия",
    "Участники: ООО «Вектор», Банк России",
    "Guests: Breakfast, Lunch and Dinner",
    "Children: Under Five, Under Ten",
    "확인: 신청서, 주민등록증, 통장사본",
    "참조: 시행령, 고시문, 안내문",
    "대상자: 임산부, 노약자, 어린이",
    "명단\n가나다순\n아래 참조",
    "Кому: Всем сотрудникам",
    "Many thanks\nKind Regards",
    "お願いします。\n以上",
    "お願いいたします。\n添付資料",
    "14:02 Error: timeout\n14:03 Warning: retry\n14:04 Info: done",
    "수상자: 대상, 금상, 은상",
    "교육생: 전원 참석, 신청자 없음",
])
def test_the_same_layouts_without_people(engine, text):
    assert [s.text for s in engine.detect(text) if s.category.value == "person"] == []


@pytest.mark.parametrize("text, names", [
    ("Dear Ms Mokoena,\nThank you for your letter.", ["Mokoena"]),
    ("Dear Thandiwe,\nI hope you are well.", ["Thandiwe"]),
    ("Hi Bjarne, are you free?", ["Bjarne"]),
    ("편소이 귀하\n아래와 같이 통지합니다.", ["편소이"]),
    ("뇌만근 님께", ["뇌만근"]),
    ("小鳥遊 凪 様\n拝啓", ["小鳥遊 凪"]),
    ("Уважаемая Вилена Аркадьевна!", ["Вилена Аркадьевна"]),
    ("Здравствуйте, Радмила!", ["Радмила"]),
    ("My name is Xiadani and I live in Leeds.", ["Xiadani"]),
    ("I'm Bjarne from accounts.", ["Bjarne"]),
    ("저는 뇌만근이라고 합니다.", ["뇌만근"]),
    ("제 이름은 편소이입니다.", ["편소이"]),
    ("私は小鳥遊と申します。", ["小鳥遊"]),
    ("Меня зовут Радмила Ким.", ["Радмила Ким"]),
    ("This is Thandiwe calling about the boiler.", ["Thandiwe"]),
    ("Ask for Oona at reception.", ["Oona"]),
    ("Contact Bjarne on 0113 496 0021.", ["Bjarne"]),
    ("문의: 편소이 010-3344-9021", ["편소이"]),
    ("問い合わせ:小鳥遊 090-7721-0034", ["小鳥遊"]),
    ("Обращайтесь к Радмиле Ким, тел. +7 911 334-90-21", ["Радмиле Ким"]),
    ("My son Bjarne and my daughter Oona live with me.", ["Bjarne", "Oona"]),
    ("우리 아들 편도준이가 다쳤어요.", ["편도준"]),
    ("息子の凪が熱を出しました。", ["凪"]),
    ("Моя дочь Радмила болеет.", ["Радмила"]),
    ("Thandiwe's passport was found.", ["Thandiwe"]),
    ("Mr Skúlason and Mrs Pellinen-Achterberg attended.", ["Skúlason", "Pellinen-Achterberg"]),
    ("c/o Thandiwe Mokoena", ["Thandiwe Mokoena"]),
    ("FAO Bjarne Skúlason", ["Bjarne Skúlason"]),
])
def test_greetings_introductions_and_relatives(engine, text, names):
    covered = {i for s in engine.detect(text) for i in range(s.start, s.end)}
    assert [n for n in names if not set(range(text.index(n), text.index(n) + len(n))) <= covered] == []


@pytest.mark.parametrize("text", [
    "This is Customer Services speaking. This is urgent from us.",
    "The company's email, Today's birthday, Britain's mother tongue, Apple's phone business.",
    "Attn: Accounts Payable. FAO The Manager. c/o Reception Desk",
    "Меня зовут на работу. Здравствуйте, коллеги! Привет, Мир!",
    "Моя жена Врач. Обращайтесь к Администрации Города, тел. 8",
    "저는 학생이라고 합니다. 제가 문제라고 하며",
    "夫の収入が減った。妻の実家に行く。娘の学校は遠い。息子の将来を考える。妻の愛情に感謝。",
    "会社と申します。お客 様へ。各位 様",
    "担当 営業部 03-1234-5678。連絡先 本社 03-1234-5678",
    "兄の結婚を祝う。妹の美容院は近い。夫の光熱費が高い。",
])
def test_the_same_sentences_without_a_name(engine, text):
    assert [s.text for s in engine.detect(text) if s.category.value == "person"] == []


@pytest.mark.parametrize("text, names", [
    ("担当者の蛭子井が確認しました。", ["蛭子井"]),
    ("患者の薬袋さんは昨日退院した。", ["薬袋"]),
    ("本件の責任者は五百旗頭です。", ["五百旗頭"]),
    ("原告栗花落は被告に対し支払を求めた。", ["栗花落"]),
    ("証人の十二月晦日氏が証言した。", ["十二月晦日"]),
    ("看護師の目(さっか)が対応。担当医 躑躅森先生。", ["躑躅森"]),
    ("社員の左衛門三郎に連絡した。", ["左衛門三郎"]),
    ("被害者の春夏冬は軽傷だった。", ["春夏冬"]),
    ("顧客の御薬袋様よりお電話。", ["御薬袋"]),
    ("委託者の七五三掛と受託者の月見山は合意した。", ["七五三掛", "月見山"]),
    ("Клиент Непейвода обратился в банк.", ["Непейвода"]),
    ("Врач Черноус назначила лечение.", ["Черноус"]),
    ("Ответчик Гогоберидзе не явился.", ["Гогоберидзе"]),
    ("Сотрудница Нурмагомбетова уволилась.", ["Нурмагомбетова"]),
    ("Арендатор Дейнека обязуется платить.", ["Дейнека"]),
    ("Истица Рабинович требует компенсации.", ["Рабинович"]),
    ("Пострадавшего Мамырбаева доставили в больницу.", ["Мамырбаева"]),
    ("Представитель истца Шевардова пояснила.", ["Шевардова"]),
    ("Менеджер Ли Цзянь перезвонит завтра.", ["Ли Цзянь"]),
    ("По словам Непейводы, договор подписан.", ["Непейводы"]),
    ("Доверенность выдана Черноус Алле Юрьевне.", ["Черноус Алле Юрьевне"]),
    ("The tenant, Nkemdirim, paid late.", ["Nkemdirim"]),
    ("Our client Oyelaran signed the lease.", ["Oyelaran"]),
    ("Nurse Achterberg gave the injection.", ["Achterberg"]),
    ("The claimant Szczepaniak alleges negligence.", ["Szczepaniak"]),
    ("Detective Quintanilla-Boyd interviewed him.", ["Quintanilla-Boyd"]),
    ("According to Mukhopadhyay, the report was late.", ["Mukhopadhyay"]),
    ("The driver was identified as Tjandrawinata.", ["Tjandrawinata"]),
    ("It was signed by Vaitkevičius on Monday.", ["Vaitkevičius"]),
    ("Our employee Ngozi was injured at work.", ["Ngozi"]),
    ("The complaint against Okonjo was dropped.", ["Okonjo"]),
    ("Tjandrawinata told police he was asleep.", ["Tjandrawinata"]),
    ("I spoke with Xolani about the invoice.", ["Xolani"]),
])
def test_an_unusual_name_after_a_role(engine, text, names):
    covered = {i for s in engine.detect(text) for i in range(s.start, s.end)}
    assert [n for n in names if not set(range(text.index(n), text.index(n) + len(n))) <= covered] == []


@pytest.mark.parametrize("text", [
    "Клиент Сбербанка обратился. Сотрудник Яндекса уволился. Адвокат Московской коллегии. Врач Боткинской больницы.",
    "Арендатор Арендодателю платит. Заказчик Подрядчика уведомляет. По данным Росстата, цены выросли. По мнению Минфина, это верно. По словам Кремля, всё хорошо.",
    "Менеджер по продажам. Учитель Истории. Водитель Тойоты скрылся. Гражданин Российской Федерации. Гражданин России. Судья Верховного суда. Студент Университета.",
    "担当者は石川県に住む。社員は東京に行く。利用者は渋谷区から乗る。担当者の意見が出た。患者の症状は軽い。弁護士の助言を得た。",
    "九条を守る。京極の町。憲法九条の改正。",
])
def test_a_role_followed_by_something_else(engine, text):
    assert [s.text for s in engine.detect(text) if s.category.value == "person"] == []


def test_a_long_chat_is_read_quickly():
    text = "\n".join(f"[14:{i % 60:02d}] Thandiwe: message {i}\n[14:{i % 60:02d}] 편소이: 네" for i in range(3000))
    began = time.process_time()
    assert len(NameListDetector().detect(text)) == 6000
    assert time.process_time() - began < 5
