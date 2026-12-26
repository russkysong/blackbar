"""People called by one name only: "수연 언니", "@준환", "Федор, привет", "spoke to Vivek today", "山田まで連絡"."""

from __future__ import annotations

import re
from functools import lru_cache

from redactor.detection.japanese_names import _FAMILY, _STARTS
from redactor.detection.korean_given import _COMMON, _MODERN, _NATIVE
from redactor.detection.korean_names import NAME_ENDING
from redactor.detection.latin_names import _known
from redactor.detection.russian import _FEMALE, _MALE, _given_forms
from redactor.models import Category, Source, TextSpan

# Given names that are nouns first ("수정 팀장" may be a correction and a team leader).
_NOUNS_KO = frozenset(
    "가을 강산 강호 겨울 경호 경우 경주 고은 구슬 기정 기호 나래 노을 누리 다인 달래 도형 동원 동호 만수 문수 문호 미성 미소 민원 민주 보람 봄이 상규 상수 상원 상현 상호 샛별 서경 서진 선호 성공 성미 성숙 성우 성은 성인 성장 성현 "
    "소정 송이 수완 수정 수호 승기 승리 승용 시안 시원 시형 시영 신호 아름 아람 여름 연주 연정 연기 영상 영식 영원 영재 영주 영남 예나 예지 예찬 요한 용기 용식 용수 우수 우석 우현 원석 원영 유리 유성 유정 유지 유나 유기 은하 은행 의정 이든 이룸 이슬 이안 인규 "
    "인선 인성 인수 인상 인정 일환 자영 자자 자수 재고 재석 재연 재원 재일 재정 재현 전원 전기 정국 정규 정기 정남 정도 정리 정상 정석 정수 정숙 정식 정원 정인 정자 정지 정태 정학 제현 종대 종만 종수 종종 주민 주미 주안 주의 주연 주형 준비 준수 중기 중현 지나 지도 지명 지방 지선 지성 지수 지연 지원 지은 진상 진실 "
    "진성 진정 진주 진행 창고 창원 창호 초록 초롱 태도 태양 필립 하나 하늘 하진 한결 한빛 한울 해성 현대 현상 현수 현실 현장 현재 현지 형식 화자 화정 효성 희망 희석 희원".split())
# Even "님" does not make these a person: "지원 팀장님" may lead support, "정상 환자분" is a healthy patient.
_STAY_NOUNS_KO = frozenset(
    "경우 경호 민원 상호 성공 성인 성장 수호 시안 시원 연기 영상 영재 요한 용기 우수 유리 유지 유기 은행 의정 인상 인정 일환 재고 재원 재정 전원 전기 정국 정규 정기 정도 리정 정상 정식 정원 정지 정리 종종 주민 주의 준비 중기 지나 지도 지명 지방 지원 진상 진실 진행 창고 창원 태도 하나 하늘 현대 현상 현실 현장 현재 현지 형식 희망 "
    "가을 겨울 여름 강산 노을 수정 승리 승용 초록 태양 이슬 구슬 송이".split())
_KIN_KO = r"(?:언니|오빠|누나|누님|형님|형|선배|후배|쌤|샘|엄마|아빠|어머니|아버지|어머님|아버님|할머니|할아버지|할머님|이모|삼촌|고모|동생|이모님|어린이|아기|아가)"
_RANK_KO = r"(?:대리|과장|부장|차장|팀장|실장|사원|주임|매니저|책임|선임|수석|프로|파트장|본부장|이사|상무|전무|대표|원장|소장|반장|선생|간호사|기사|학생|환자|산모|담임|코치|감독|작가|기자|교수|변호사|회원|고객|손님|보호자|집사|권사|성도|강사|조교|인턴|점장|디자이너|개발자)"
_AFTER_TITLE_KO = r"(?:님|분)?(?:이랑|랑|한테|에게|께서|께|하고|이나|이|가|은|는|을|를|의|와|과|도|만|네|입니다|이에요|예요|인데|이고)?(?![가-힣])"

_NOUNS_RU = frozenset("вера надежда любовь роман лев роза лилия слава майя злата август марс владимир лада мира виктория софия света ада ия кира рада ева лия эра ян мая тема тёма поля марк рома лена стас мила гоша дина".split())
_SHORT_RU = ("Саша Маша Катя Наташа Света Оля Таня Аня Юля Дима Серёжа Сережа Коля Вова Миша Паша Женя Лена Настя Ваня Костя Гена Лёша Леша Алёша Алеша Гриша Даша Ксюша Вика Рита Люда Люба Надя Соня Полина Лиза Витя Толя Вася Петя Федя Стёпа Стас Антоша Боря "
             "Валя Галя Зина Ира Ириша Кристя Лида Лара Марго Нюра Поля Рома Тоня Тёма Тема Юра Яша Лёва Митя Никитка Олежка Гоша Жора Илюша Макс Тимоша Арина Алина Дина Эля Мила Таисия Богдан Савелий Демид Мирон Глеб Тихон Елисей Марк".split())
_VERB_RU = r"(?:не[ ]|уже[ ]|вчера[ ]|сегодня[ ]|завтра[ ]|опять[ ]|снова[ ]|тоже[ ]|сам[а]?[ ]|мне[ ]|ещё[ ])*(?:[а-яё]{2,}(?:ла|лась|ал|ил|ел|ул|ыл|лся|ет|ит|ёт|ется|ится|ут|ют|ат|ят)|болеет|дома|здесь|там|в[ ]отпуске|на[ ]больничном|будет|может|просит|за)(?![а-яё])"
# "Вера" is faith and "Надежда" hope: they need something only a person did.
_DID_RU = r"(?:вчера[ ]|сегодня[ ]|уже[ ]|не[ ]|опять[ ]|снова[ ]|мне[ ]|тоже[ ])*(?:по|пере|при|за|на)?(?:звонил|писал|сказал|говорил|спрашивал|спросил|просил|приш[её]л|приехал|приходил|приезжал|забрал|забирал|уш[её]л|уехал|ответил|заболел|болел|опоздал|принес|прин[её]с|подписал|купил|отправил|прислал|встретил|обещал|жаловал)[а-яё]*(?![а-яё])"
_HELLO_RU = r"(?:[Пп]ривет(?:ик)?|[Зз]дравствуй(?:те)?|[Дд]обр(?:ый|ое|ого)[ ](?:день|вечер|утро|дня)|[Сс]пасибо|[Пп]ока|[Уу]важаем(?:ый|ая)|[Дд]орог(?:ой|ая)|[Мм]ил(?:ый|ая)|[Сс][ ]уважением|[Тт]во[йя]|[Вв]аш[а]?|[Цц]елую|[Оо]бнимаю)"

_NOUNS_EN = frozenset(
    "julia ruby jenkins pascal elm swift crystal scala apollo athena hermes atlas nova iris claude alexa siri travis jasper linus watson cassandra hudson ember aurora gemma vera ray dora sam ada maven angeles bruno valeria pandora angular flora fauna "
    "electra selene phoebe delta gale misty sandy rocky buddy sonny happy lucky dusty rusty frances paris vienna milan asia kent devon kerry shannon clyde avon derby stanley morgan mason harper bentley tesla cooper dell oracle eclipse "
    "melody harmony lyric piper cherry olive basil rosemary sage clementine peaches berry penny bob jack jill dick rob pat sue drew dawn eve robin martin jay wren merry carol gene bea bert ernie elmo alice eva tim tom tony "
    "marina regina victor constance prudence patience charity mercy earnest rusty sterling august guy norm rich max leo".split())
_SAID = (r"(?:called|rang|phoned|texted|emailed|messaged|said|says|told|asked|asks|wants|wanted|needs|needed|went|came|left|sent|brought|took|picked|dropped|visited|arrived|agreed|refused|confirmed|reported|mentioned|thinks|knows|lives|works|won't|can't|cannot|hasn't|didn't|doesn't|isn't|wasn't|"
         r"is[ ](?:off|out|away|on|at|in|coming|going|sick|ill|late|not|still|back|here|fine|ok|our|my|the[ ]one)|was[ ](?:off|out|away|here|late|not|upset|ill|sick|in|at)|will[ ](?:call|ring|be|send|bring|come|pick|check|do|let)|has[ ](?:a|the|been|gone|left|not|asked|sent|got|to)|and[ ](?:I|me)|or[ ](?:I|me)|signed|moved|paid|died|fell|cried|slept|ate|seemed|appeared)(?![a-z])")
_TO = (r"(?:(?:spoke|spoken|speak|speaking|talk|talked|talking|chat|chatted|met|meeting|dinner|lunch|coffee|living|lives|stay|stayed|staying|agreed|sat)[ ](?:to|with)|ask|asked|tell|told|call|called|ring|rang|text|texted|email|emailed|phone|phoned|see|saw|meet|remind|reminded|let|help|visit|visited|"
       r"collect|collected|message|messaged|invite|invited|cc|bcc|attn|from|contact|chase|chased|love|thank|for|by|with|to|and|told|pay|paid|give|gave|send|sent)")
_SIGNED = r"(?:regards|wishes|thanks|cheers|love|sincerely|faithfully|yours|xx?x?|soon|care|best)"


@lru_cache(maxsize=1)
def _names_ko() -> frozenset[str]:
    return frozenset(n for n in _COMMON | _MODERN | _NATIVE if len(n) == 2)


@lru_cache(maxsize=1)
def _plain_forms() -> frozenset[str]:
    return frozenset([*_MALE, *_FEMALE, *_SHORT_RU])


@lru_cache(maxsize=1)
def _russian_forms() -> dict[str, bool]:
    """Every case form, and whether the name is a word or a place as well."""
    out: dict[str, bool] = {}
    for name in [*_MALE, *_FEMALE, *_SHORT_RU]:
        noun = name.lower() in _NOUNS_RU
        for form in _spelled(_given_forms(name)) | {name}:
            out[form] = out.get(form, False) or noun
    return out


def _spelled(pattern: str) -> set[str]:
    """"Маш(?:а|и)" as the words it stands for."""
    m = re.fullmatch(r"([^()?|]+)(?:\(\?:([^()]*)\)(\??))?", pattern)
    if not m:
        return set()
    stem, ends, optional = m.groups()
    return ({stem + e for e in ends.split("|")} if ends else {stem}) | ({stem} if optional else set())


_CHAT_KO = re.compile(r"(?m)^[ \t]*(?:\[?\d{1,2}:\d{2}\]?[ ]?)?([가-힣]{2})(?=[ ]?[:：][ ]?\S)")
_TITLED_KO = re.compile(rf"(?<![가-힣])([가-힣]{{2}})(?=[ ]?(?:{_KIN_KO}|({_RANK_KO})){_AFTER_TITLE_KO})")
_SPOKEN_TO_KO = re.compile(r"(?:(?<=@)([가-힣]{2})(?![가-힣])|(?<![가-힣])([가-힣]{2})(?=(?:이)?(?:한테|한테서|에게|에게서|께|께서|랑)(?![가-힣]))|(?<![가-힣])([가-힣]{2})(?=[아야](?:[ ,!?~.\n](?![ ]?(?:님|씨|군|양|환자|고객|학생|선생))|$)))")

_CAP_RU = re.compile(r"(?<![А-Яа-яЁё«\"-])[А-ЯЁ][а-яё]+(?![А-Яа-яЁё»-])")
_PLACE_BEFORE_RU = re.compile(r"(?:св\.|свят\w+|собор\w*|церк\w+|монастыр\w*|икон\w+|блаженн\w+|имени|им\.|ул\.|улиц\w+|пр\.|проспект\w*|пер\.|храм\w*|город\w*|г\.|остров\w*|озер\w+|рек\w+|в|во|из|магазин\w*|салон\w*|кафе|фирм\w+|марк\w+|роман\w*)[ ]$", re.I)

_CAP_EN = r"([A-Z][a-z]{2,13})(?![A-Za-z'’@.-]|[ ][A-Z][a-z])"
_RULES_EN = tuple(re.compile(rule) for rule in (
    rf"(?m)(?:^|(?<=[.!?\n>] )|(?<=[a-z,] )){_CAP_EN}(?=[ ]{_SAID})",
    rf"(?<![A-Za-z])(?i:{_TO})[ :]{{1,2}}{_CAP_EN}(?=[ ]?(?:[,.!?;:)\n]|$|[a-z]))",
    rf"(?m)(?<![A-Za-z])(?i:hi|hey|hello|dear|morning|afternoon|evening)[ ]{_CAP_EN}(?=[ ]?(?:[,!.\n–-]|$|and[ ]))",
    rf"(?<![A-Za-z])(?i:{_SIGNED})[,.!]?[ ]?\n?{_CAP_EN}(?=[ ]?(?:x+)?[ ]*(?:[.\n]|$))",
    r"(?m)^[ \t]*(?:\[?\d{1,2}:\d{2}\]?[ ]?)?([A-Z][a-z]{2,13})(?=:[ ][a-zA-Z])",
    r"(?<![A-Za-z])([A-Z][a-z]{2,13})(?=['’]s[ ](?:phone|mobile|number|mum|mom|dad|mother|father|wife|husband|son|daughter|birthday|address|house|flat|room|car|email|school|appointment|file|record|medication|sister|brother|partner|statement|laptop|bag|shift|desk|manager|email)(?![a-z]))",
))

_FAMILY_JA = rf"{_STARTS}(?:{_FAMILY})"
_CHILD_JA = re.compile(r"(?<![一-龯々ァ-ヶー])((?!赤|坊|兄|姉|弟|妹|爺|婆|嫁|孫|皆|君|僕|父|母|主|子様|子供|息子|娘)[一-龯々]{1,3})(?=(?:ちゃん|くん)(?![ぁ-ん]*づけ))")
_GIVEN_JA = "|".join(
    "蓮 湊 陽翔 樹 碧 悠真 蒼 律 朝陽 大翔 陽太 悠斗 颯太 翔太 健太 拓海 大輔 直樹 健一 和也 達也 哲也 雄太 翼 陽菜 陽葵 結愛 凛 葵 結衣 美咲 莉子 芽依 紬 咲良 杏 美月 七海 彩花 愛美 真由美 由美子 美和子 直美 恵子 裕子 智子 陽子 洋子 幸子 和子 節子 久美子 麻衣 沙織 香織 千尋 優花 花音 "
    "琴音 心春 美桜 紗季 奈々 遥 楓 悠人 隼人 海斗 亮太 圭介 浩二 浩一 誠一 俊介 慎吾 祐介 雄大 和真 奏太 晴翔 新太 智也 直人 裕太 康平".split())
_ALONE_JA = re.compile(rf"(?<![一-龯々ァ-ヶー])({_GIVEN_JA})(?=(?:は|が|に|を|も|と|から|より|の(?:お|ご|母|父|担任|熱|薬|件|分))(?![一-龯々]*市))")
_PLACES_JA = frozenset("千葉 福島 福岡 長崎 宮崎 山口 石川 富山 宮城 秋田 山形 青森 岩手 長野 岐阜 静岡 三重 滋賀 奈良 香川 徳島 高知 大分 佐賀 熊本 札幌 仙台 横浜 川崎 神戸 広島 岡山 松山 高松 渋谷 新宿 目黒 大宮 立川 吉祥寺 成田 上野 品川 三島 松本 甲府 豊田 岡崎".split())
_RULES_JA = (
    re.compile(rf"(?m)^[ 　]*({_FAMILY_JA})(?=(?:です|でございます)[。、,]?[ 　]*(?:よろしく|お世話|いつも|先ほど|先日|本日|ただいま|お疲れ))"),
    re.compile(rf"({_FAMILY_JA})(?=(?:殿|君)(?:[、。,:： 　\n（(]|が|は|に|を|の|と|も|へ|より|から|$))"),
    re.compile(rf"({_FAMILY_JA})(?=(?:まで|宛に|宛てに|あてに)[、]?(?:ご|お)?(?:連絡|電話|問い合わせ|一報|返信|返事|申し出|声が|提出|送付))"),
)


class LoneFirstNameDetector:
    name = "lone_first_names"

    def detect(self, text: str) -> list[TextSpan]:
        # Read once as written and once with single line breaks as spaces: "I spoke to\nEugenia today".
        found = self._find(text) | self._find(re.sub(r"(?<=\S)\n(?=\S)", " ", text))
        return [TextSpan(start=a, end=b, text=text[a:b], category=Category.PERSON, confidence=0.8, sources=[Source.STRUCTURE], subtype="name_list") for a, b in sorted(found)]

    def _find(self, text: str) -> set[tuple[int, int]]:
        found: set[tuple[int, int]] = set()
        sure: set[str] = set()
        if re.search(r"[가-힣]", text):
            names = _names_ko()
            chats = [m for m in _CHAT_KO.finditer(text) if m.group(1) in names]
            chatting = sum(m.group(1) not in _NOUNS_KO for m in chats)
            for m in chats:
                if m.group(1) not in _NOUNS_KO or chatting:
                    found.add(m.span(1))
            for m in _TITLED_KO.finditer(text):
                if m.group(1) in names and (
                        m.group(1) not in _NOUNS_KO or not m.group(2)
                        or m.group(1) not in _STAY_NOUNS_KO and re.match(rf"[ ]?{_RANK_KO}(?:님|분)", text[m.end(1):])):
                    found.add(m.span(1))
            for m in _SPOKEN_TO_KO.finditer(text):
                group = next(n for n in (1, 2, 3) if m.group(n))
                if m.group(group) in names and (group != 3 or (ord(text[m.end(3)]) == ord("아")) == ((ord(m.group(3)[-1]) - 0xAC00) % 28 != 0)):
                    if m.group(group) not in _NOUNS_KO or group == 1 or group == 2 and re.match(r"(?:이)?(?:한테|에게|께)", text[m.end(2):]):
                        found.add(m.span(group))
            if found:
                found |= {m.span(1) for m in re.finditer(r"(?<![가-힣])([가-힣]{2})(?=이?(?:는|가|도)[ ]|은[ ])", text) if m.group(1) in names and m.group(1) not in _NOUNS_KO}
            sure |= {text[a:b] for a, b in found if text[a:b] not in _NOUNS_KO}
            for name in sure:
                found |= {m.span() for m in re.finditer(rf"(?<![가-힣]){name}(?={NAME_ENDING}?(?![가-힣]))", text)}
        if re.search(r"[А-Яа-яЁё]{3}", text):
            forms = _russian_forms()
            for m in _CAP_RU.finditer(text):
                noun = forms.get(m.group())
                if noun is None or re.match(r"[ ][А-ЯЁ]", text[m.end():m.end() + 2]):
                    continue
                before = text[max(0, m.start() - 24):m.start()]
                # Only the plain form does something or is spoken to: "Темы включают" is about topics.
                spoken = bool(m.group() in _plain_forms() and re.match(rf"(?:,[ ][а-яё]|:[ ]|[ ]{_VERB_RU})" if not noun else rf"(?:,[ ](?:привет|пожалуйста|здравствуй|спасибо|ты|вы|можешь|можете|позвони|перезвони|напиши|скажи)|[ ]{_DID_RU})", text[m.end():m.end() + 40]) or re.search(rf"{_HELLO_RU},?[ \n]$", before))
                opens = not before.strip() or before.rstrip()[-1] in ".!?:;\n—•*-" or before[-1] == "\n"
                # "Сон Василия." is a title; "Передай Тимуру." is not.
                titled = bool(re.search(r"(?:^|[.!?\n][ ]?)[А-ЯЁ][а-яё]*(?<!й)(?<!и)(?<!ь)(?<!те)(?<!л)(?<!ла)(?<!т)[ ]$", before)) and text[m.end():m.end() + 1] in ("", ".", "\n")
                if spoken or not noun and not titled and not opens and not _PLACE_BEFORE_RU.search(before):
                    found.add(m.span())
        if re.search(r"[a-z]{3}", text):
            english = {m.span(1) for rule in _RULES_EN for m in rule.finditer(text) if m.group(1).lower() in _known() and m.group(1).lower() not in _NOUNS_EN}
            for name in {text[a:b] for a, b in english}:
                english |= {m.span() for m in re.finditer(rf"(?<![\w'’@./-]){name}(?![\w@/-]|\.\w|[ ][A-ZÀ-Þ][a-zß-ÿ]|[ ]&)", text)}
            found |= english
        if re.search(r"[ぁ-ん殿君]", text):
            children = {m.span(1) for m in _CHILD_JA.finditer(text)}
            # Where one child goes by a first name, the others do too.
            found |= children | ({m.span(1) for m in _ALONE_JA.finditer(text)} if children else set())
            found |= {m.span(1) for rule in _RULES_JA for m in rule.finditer(text) if text[m.end(1)] in "殿君" or m.group(1) not in _PLACES_JA}
        return found
