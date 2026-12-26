"""Names where the layout says a person stands there: attendee lists, sign-offs, chats, approval lines.

"참석자⏎1. 편소이", "С уважением,⏎Цой Вилена", "[14:02] Thandiwe: …", "作成:小鳥遊 / 確認:勅使河原".
"""

from __future__ import annotations

import re

from redactor.detection.name_columns import _HEADINGS, _NAME_SHAPE, _is_name, _key
from redactor.detection.precision import looks_distinctive
from redactor.models import Category, Source, TextSpan

_LIST_OF_PEOPLE = (
    r"(?:(?i:attendees|present|(?:joint[ ])?(?:tenants|landlords|buyers|sellers|vendors|purchasers|applicants|owners|occupiers|borrowers|guarantors)|directors|trustees|executors|beneficiaries|shareholders|signatories|parents|guardians|in attendance|also present|participants|apologies(?: for absence)?|absent|absentees|members present|guests|speakers|panel(?:l)?ists|residents|household members|passengers|"
    r"guest list|team members|children|dependants|witnesses|distribution list)|"
    r"(?:회의[ ]?)?(?:참석자|참가자|참여자|출석자|불참자|결석자|참석|불참|결석|출석|배석자|배석)(?:[ ]?명단)?|명단|수상자|합격자|당첨자|대상자(?:[ ]?명단)?|동거인|동거[ ]?가족|탑승자|투숙객|발표자|교육생|신입사원|"
    r"(?:出席|欠席|参加|受賞|合格|当選|同居|搭乗|宿泊|発表|対象)者(?:名簿|一覧)?|出席|欠席|同席者|名簿|"
    r"(?i:присутствовали|отсутствовали|участники|приглашены|приглашённые|присутствующие|список[ ](?:участников|сотрудников|группы|учеников|пассажиров|присутствующих)|члены[ ]комиссии|состав[ ]комиссии))")
_HEADING_LINE = re.compile(rf"^[ \t■□●○◆▶*#\d.)]*{_LIST_OF_PEOPLE}(?:[ ]?[(（][^()（）\n]{{1,16}}[)）])?[ \t]*[:：]?[ \t]*$", re.M)
_HEADING_INLINE = re.compile(rf"(?<![A-Za-zА-Яа-яё가-힣一-龯]){_LIST_OF_PEOPLE}[ \t]*[:：][ \t]*(?=\S)([^\n]{{2,300}})")
_BULLET = re.compile(r"[ \t　]*(?:[-–—•·・*●○▪◦‣]|\(?\d{1,3}[.)]|[①-⑳]|[가-하][.)])?[ \t　]*")

_ACTION_LABEL = re.compile(
    r"(?<![A-Za-zА-Яа-яё가-힣一-龯])(?:(?:최초[ ]?)?(?:작성|검토|승인|결재|기안|확인|접수|상담|처리|발신|수신|참조|입력|촬영|통역|번역|감수)(?:자)?|보낸[ ]?사람|받는[ ]?사람|숨은[ ]?참조|"
    r"(?:作成|確認|承認|検印|起案|照査|査閱|査閲|記入|入力|受付|対応|発信|受信|翻訳|校閲)(?:者)?|差出人|宛先|送信者|"
    r"(?i:исполнитель|проверил[аи]?|утвердил[аи]?|согласовал[аи]?|составил[аи]?|подготовил[аи]?|принял[аи]?|сдал[аи]?|отправитель|получатель|кому|от[ ]кого|от|копия))"
    r"[ \t]*[:：][ \t]*(?=(\S[^\n:：]{1,160}))")
_APPROVED_RU = re.compile(r"(?i:утвердил|проверил|согласовал|составил|подготовил)[аи]?[ ]([А-ЯЁ][а-яё]+(?:-[А-ЯЁ][а-яё]+)?[ ][А-ЯЁ]\.(?:[ ]?[А-ЯЁ]\.)?)")

_SIGN_OFF = re.compile(
    r"^[ \t]*(?:(?i:(?:kind|warm|best|kindest|warmest|with kind|with best)?[ ]?regards|best wishes|all the best|many thanks|thanks(?: again| so much)?|thank you|yours (?:sincerely|faithfully|truly)|sincerely|cheers|love|best|warmly|respectfully)[,.!]?"
    r"|[^\n]{0,40}(?:감사합니다|고맙습니다|부탁드립니다|부탁드리겠습니다|올림|드림)[.!]?|[^\n]{0,40}(?:お願いいたします|お願い致します|お願いします|お願い申し上げます)[。.]?|敬具|草々|かしこ"
    r"|(?i:с уважением|с наилучшими пожеланиями|с благодарностью|всего доброго|искренне ваш[аи]?|спасибо)[,.!]?)[ \t]*\n(?:[ \t]*\n){0,2}[ \t—–-]*([^\n]{2,40})", re.M)
_SIGNED_BY_A_ROLE = re.compile(r"(?i)(?:администра(?:тор|ция)|менеджер|служба|отдел|команда|редакция|поддержка|бухгалтерия|директор|секретар|председател|ваш[аи]? |reception|admin|support|management|the |your |team|customer|관리자|담당자|운영자|事務局|管理者|担当者|総務部)[^\n]{0,30}$")
_CHAT = re.compile(
    r"^[ \t]*[\[(]?(?:\d{4}[./-]\d{1,2}[./-]\d{1,2}[,.]?[ ])?(?:오전|오후|午前|午後)?[ ]?\d{1,2}:\d{2}(?::\d{2})?(?:[ ]?[AaPp][Mm])?[\])]?[ \t]*[-–—|]?[ \t]*([^\n:：\d]{2,30}?)[ \t]*[:：>][ \t]?(?=\S)", re.M)

_RU = r"[А-ЯЁ][а-яё]+(?:-[А-ЯЁ][а-яё]+)?"
_EN = r"[A-ZÀ-Þ][a-zà-ÿ]+(?:[-'’][A-Z]?[a-zà-ÿ]+){0,2}"
_CASE = r"(?:а|я|у|ю|ом|ем|ём|е|ы|и|ой|ей|ого|его|ому|ему|ым|им|ая|ую)?"
_ROLE_RU = (
    r"(?:клиент|клиентк|пациент|пациентк|врач|доктор|медсестр|ответчик|ответчиц|ист(?:ец|ц)|истиц|арендатор|арендодател[ья]|пострадавш|потерпевш|свидетел[ья]|менеджер|сотрудник|сотрудниц|работник|работниц|адвокат|"
    r"судь|следовател[ья]|нотариус|заявител[ья]|заявительниц|покупател[ья]|продав(?:ец|ц)|заказчик|подрядчик|водител[ья]|учител[ья]|учительниц|ученик|учениц|студент|студентк|инженер|юрист|бухгалтер|гражданин|"
    r"гражданк|господин|госпож|обвиняем|подозреваем|наследник|наследниц|должник|заёмщик|заемщик|поручител[ья]|курьер|оператор|мастер|сосед|соседк|коллег|кассир|охранник|тренер|воспитател[ья])")
# Russian writes only names with a capital, so "врач Черноус" is a person, unless it is a firm or another party.
_AFTER_ROLE_RU = re.compile(rf"(?<![А-Яа-яЁё-])(?i:{_ROLE_RU}){_CASE}[ ]({_RU}(?:[ ]{_RU}){{0,2}})(?![А-Яа-яЁё«-])")
_SAYS_RU = re.compile(rf"(?i:по (?:словам|мнению|просьбе|заявлению|версии|данным))[ ]({_RU}(?:[ ]{_RU}){{0,2}})(?=,)")
_FIRM_RU = re.compile(
    r"(?i).*(?:банк|пром|нефт|газ|телеком|авиа|маркет|строй|инвест|торг|транс|страх|холдинг|групп|сервис|энерг|фарм|металл|яндекс|гугл|майкрософт|озон|авито|мегафон|билайн|почт|жкх)|"
    r"(?:Мин|Рос|Гос|Глав|Мос|Лен|Обл|Гор|Рай)[а-яё]{3,}|.*(?:ск(?:ий|ая|ое|ого|ой|ому|им|ую)|н(?:ый|ая|ое|ого|ой|ому))$|"
    r"(?:Росси|Москв|Украин|Казахстан|Беларус|Европ|Кита|Петербург|Арендатор|Арендодател|Заказчик|Исполнител|Подрядчик|Покупател|Продав|Сторон|Работник|Работодател|Клиент|Договор|Закон|Банк|Кредитор|Заёмщик|Заемщик|Истец|Истц|Ответчик|Суд|Акт|Приложени|Компани|Обществ|Арбитраж|Конституци|Кодекс|Интернет|Кремл|Дум|Истори|Математик|Физик|Хими|Литератур|Университет|Институт|Академи|Школ|Лице|Гимнази|Тойот|Лад|Киа|Хонд|Форд|БМВ|Мерседес|Рено|Ауди|Обязан|Бог)[а-яё]*$")

# Sentences that say a name comes next: an introduction, a relative, someone's belongings.
_SPOKEN = (
    re.compile(rf"(?<![A-Za-z])This is ({_EN}(?: {_EN})?)(?= (?:calling|speaking|here|from)\b)"),
    re.compile(rf"(?<![\w'’-])({_EN}(?: {_EN})?)['’]s (?=(?:passport|birthday|mobile|phone|mother|father|mum|mom|dad|husband|wife|partner|parents|brother|sister|son|daughter|children|bedroom|medication|prescription|salary|"
               r"illness|diagnosis|funeral|carer|teacher|solicitor|laptop|payslip|home address|bank account|death|condition|symptoms|consent|email|e-mail)\b)"),
    re.compile(rf"(?:\bc/o|\bFAO:?|\bAttn\.?:?|(?i:for the attention of))[ ]({_EN}(?: {_EN}){{0,2}})"),
    re.compile(rf"(?i:меня зовут|(?:его|её|ее|их) зовут|по имени)[ ]({_RU}(?:[ ]{_RU}){{0,2}})"),
    re.compile(rf"(?i:здравствуйте|привет|добрый (?:день|вечер)|доброе утро|дорог(?:ой|ая)),?[ ]({_RU}(?:[ ]{_RU})?)(?=[!,.])"),
    re.compile(rf"(?<![а-яё])(?i:дочь|дочери|дочка|сын|сына|сыну|муж|мужа|жена|жены|брат|брата|сестра|сестры|внук|внучка|племянник|племянница|тётя|дядя|бабушка|дедушка)[ ]({_RU})(?![а-яё])"),
    re.compile(rf"(?i:обращаться|обращайтесь|обратитесь|звонить|звоните)[ ](?:к[ ])?({_RU}[ ]{_RU}(?:[ ]{_RU})?)(?=,?[ ](?:по[ ])?(?:тел|\+7|8))"),
    re.compile(r"(?<![가-힣])(?:저는|제가|본인은|나는)[ ]([가-힣]{2,4}?)이?라고[ ]?(?:합니다|해요|하는데|하고|하며|부르)"),
    re.compile(r"(?<![一-龯々])([一-龯々]{2,5}(?:[ 　][一-龯々ぁ-んァ-ヶー]{1,4})?|[一-龯々]{1,3}[ぁ-んァ-ヶー]{2,4})(?=と(?:申します|いいます|言います|申す者))"),
    re.compile(r"(?<![一-龯々])([一-龯々]{1,4}[ 　](?!お客|皆|各|両|お得意|お子|奥|神)[一-龯々ぁ-んァ-ヶー]{1,4})(?=[ 　]?(?:様|殿)(?![一-龯]))"),
    re.compile(r"(?:問い?合わ?せ先?|連絡先|担当)[ 　:：]+([一-龯々]{2,4}(?:[ 　][一-龯々]{1,3})?)(?=[ 　(（:：]*(?:TEL|電話)?[ 　:：]*0\d{1,3}-)"),
)
_PLACE_WITH_ACCENT = re.compile(r"(?:São|Zürich|Köln|München|Düsseldorf|Málaga|Québec|Montréal|Bogotá|Medellín|Kraków|Łódź|Gdańsk|Córdoba|León|Genève|Türkiye|Nestlé|Citroën|Škoda|Société|Crédit|Hôtel|Café|Banco|Ministère)\b")
_ACCENTED = r"[A-ZÀ-ÞĀ-Ž][a-zà-ÿā-ž]+(?:-[A-ZÀ-ÞĀ-Ž][a-zà-ÿā-ž]+)?"
_SIGNED_BY = re.compile(rf"\b(?:signed|witnessed|written|prepared|reviewed|approved|reported|examined|seen|driven|owned|completed|assessed|represented)[ ]by[ ]({_ACCENTED}(?:[ ]{_ACCENTED}){{0,2}})")
# "I saw Hope Banks": both words are ordinary, only the verb beside them says it is a person.
_WORD_GIVEN = (
    r"(?:Hope|Joy|Bill|Rose|Grace|Mark|Will|May|June|April|August|Summer|Faith|Dawn|Ivy|Lily|Daisy|Ruby|Amber|Jade|Pearl|Crystal|Chase|Grant|Frank|Rich|Drew|Dean|Miles|Cliff|Glen|Heath|Reed|Art|Gene|Jack|Pat|Rob|Sue|"
    r"Penny|Olive|Violet|Iris|Holly|Heather|Poppy|Skye|Brook|Brooke|Autumn|Melody|Harmony|Charity|Patience|Prudence|Honor|Victor|Ray|Chance|Hunter|Mason|Carter|Parker|Cooper|Taylor|Tyler|Jordan|Austin|Dallas|Chelsea|"
    r"Paris|Florence|Victoria|Virginia|Georgia|Savannah|Sydney|Angel|Destiny|Trinity|Ginger|Sandy|Rusty|Buddy|Norm|Earl|Duke|Major|Dot|Fern|Hazel|Robin|Jay|Martin|Christian|Blessing|Precious|Gift|Goodness|Mercy|Sunny|Wade|Lance|Pierce|Skip|Buck|Guy|Bob|Nick|Don|Ken|Josh|Al|Ed)")
_NOT_A_SURNAME_EN = (
    r"(?!(?:Street|Road|Lane|Avenue|Drive|Court|House|Garden|Gardens|Park|Hospital|School|Church|Day|Days|Bank|Division|Payment|Payments|Bay|Bridge|Building|Center|Centre|City|Club|College|County|Creek|Estate|Farm|Farms|Festival|"
    r"Fund|Group|Hall|Heights|Hotel|Inn|Island|Lake|Library|Lodge|Mall|Market|Meadows|Mill|Mills|Motors|Museum|Place|Plaza|Point|Pointe|Primary|Project|Resort|Ridge|River|Room|Row|Services|Square|Station|Terrace|Theatre|Theater|"
    r"Tower|Towers|Trust|University|Valley|View|Village|Villas|Way|Wood|Woods|Works|Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday|Inc|LLC|Ltd|Corp|Co|Company|Partners|Report|Review|Meeting|Edition|Release|Update|Airport|Beach|Falls|Harbor|Harbour|Springs|Hills|Ballet|Opera|Marathon|Conference|Office|Team|Class|Term|Half|Quarter|Texas|Australia|France|Italy|Ontario|Canada|Kentucky|Alabama|Florida|Carolina|Illinois|Maryland|Tech|Break|Someone|Anyone|Everyone|Complete|Completed|Was|Is|Has|You|He|She|It|They|We|The|This|That|"
    r"Funding|Training|Planning|Hiring|Billing|Opening|Closing|Listing|Rating|Pricing|Shipping|Marketing|Parking|Reading|Writing|Testing|Application|Applications|Statement|Statements|Invoice|Invoices|Fools|Sales|Results|Figures|Deadline|Newsletter|Schedule|Data|Mode|Theme|Color|Colour)\b|[A-Z][a-z]+(?:tion|sion|ment|ness|ility|ions|ments)\b)")
_VERB_AFTER = (
    r"(?=(?:'s|’s)?[ ](?:called|calls|said|says|asked|asks|is|was|has|had|will|would|did|does|paid|left|signed|wrote|told|came|went|lives|lived|works|worked|agreed|agrees|wants|wanted|needs|needed|sent|emailed|phoned|rang|confirmed|"
    r"arrived|moved|owes|complained|refused|replied|reported|resigned|collected|dropped|picked|brought|took|got|can|could|should|may|might|and I|flat|house|car|wife|husband|son|daughter|mother|father|phone|address|account|number|desk)\b)")
_BESIDE_A_VERB = re.compile(
    rf"\b(?:saw|see|met|meet|ask|asked|tell|told|call|called|contact|remind|reminded|email|emailed|phone|phoned|ring|text|texted|with|from|to|by|for|that|told|visit|visited|know|knows|knew|help|helped|thank|thanks|cc|copy|inform|informed|notify|pay|paid|invite|"
    rf"interviewed|interview|hired|hire|fired|arrested|treated|examined|named|married|and|hi|hello|dear|because|if|when|while|since)[ ]({_WORD_GIVEN}[ ]{_NOT_A_SURNAME_EN}{_ACCENTED})(?=(?:'s|’s)?(?:[.,;:!?)]|[ ][a-z]|\n|$))"
    rf"|(?:^|(?<=[.!?\n][ ])|(?<=\n))({_WORD_GIVEN}[ ]{_NOT_A_SURNAME_EN}{_ACCENTED}){_VERB_AFTER}", re.M)
_PLACE_OR_TEAM = re.compile(r"^(?:New|North|South|East|West|San|Santa|Los|Las|Saint|Great|United|The|Our|Your|This|Google|Microsoft|Apple|Amazon|Hong|Tel|Sri|Costa|Puerto|El|La)\b|\b(?:Support|Team|Office|Department|Bank|Services?|Sales|Billing|Finance|Legal|Security|Kong|Management|Group|Desk|Center|Centre|Hospital|University|School|City|County|Street|Road|Store|Shop|Pay|Cloud|Drive|Workspace|Teams|App|Online|Admin|Alerts|Notifications|Express|Direct|Insurance|Council)$")
# "details from Olumide Adeyemi. He …": mail talk names its sender in passing.
_HEARD_FROM = re.compile(
    r"\b(?i:message|details|e-?mail|call|letter|note|reply|request|word|payment|invoice|quote|feedback|voicemail|text|confirmation|response|update|approval|signature|statement|instructions)[ ](?i:from|by)[ ]"
    rf"({_ACCENTED}[ ]{_ACCENTED})(?=[.,;:!?)]|[ ](?i:about|on|at|this|and|who|that|yesterday|today|regarding|asking|saying)\b|\n|$)")
_ONE_CHARACTER_GIVEN = "凪蓮葵翔陽湊樹律暖碧蒼楓澪凛凜杏芽咲結岳翼匠駿隼颯翠柊朔昴渚遥悠"
_RELATIVE_JA = re.compile(r"(?:息子|娘|長男|長女|次男|次女|三男|三女|夫|妻|弟|妹|兄|姉|孫|甥|姪)の([一-龯々]{1,3})(?=[がはをにともへ、])")
_NOT_A_GIVEN_JA = frozenset(
    "将来 人生 友人 友達 親友 成長 結婚 幸福 健康 仕事 学費 実家 両親 家族 恋人 名義 名前 収入 年収 財産 遺産 死後 生活 世話 介護 看護 性格 成績 進学 進路 入学 卒業 大学 中学 高校 学校 部屋 洋服 写真 知人 同意 希望 意思 意志 "
    "愛情 気持 本心 夢中 未来 才能 努力 恩師 教育 養育 出産 誕生 通学 通院 入院 病院 病気 怪我 担任 保険 口座 預金 年金 給与 給料 職場 会社 上司 同僚 転職 就職 就労 離婚 再婚 親権 相続 持分 自宅 住所 電話 携帯 母校 母親 父親 子供 息子 娘".split())
_NOT_ADDRESSED_RU = frozenset("Коллеги Друзья Господа Уважаемые Дамы Клиенты Клиент Гости Ребята Все Всем Коллега Друг Подруга Мама Папа Россия Москва Мир Врач".split())
_OFFICE_RU = re.compile(r"(?i:администрац|отдел|служб|управлени|директор|менеджер|бухгалтер|поддержк|регистратур|диспетчер|секретар|юрист)")

_STATUS = re.compile(
    r".*(?:중|함|됨|완료|요망|필요|예정|대기|보류|반려|없음|미정|불가|가능|바람|요청|생략|별도|별첨|참조|이상|전원|일동|관계자|담당자|고객님|여러분|귀하|귀중|올림|드림|"
    r"中|済|未|要|不要|完了|予定|保留|待ち|なし|別紙|一同|各位|御中|部|課|室|係|局|社|店|所|委員会|事務局|他|팀|부서|처|과|실|국|센터|위원회|주식회사)$")
_NOT_PEOPLE = frozenset(
    "all everyone none nobody team staff admin system bot support unknown nil various you me us re fwd fw subject note notes ps today tomorrow yesterday warning error info debug start end break lunch dinner meeting update question answer reply "
    "все никто да нет отдел система бухгалтерия администрация дирекция руководство коллектив внимание ошибка перерыв обед начало конец вопрос ответ".split())


# Too close to ordinary words to count anywhere but here ("뇌경색").
_RARE_SURNAMES = "뇌간돈묘삼십영옹춘초포필호화환후흥"


_KOREAN_THINGS = frozenset(
    "시행령 고시문 안내문 노약자 어린이 신청서 간담회 설명회 공청회 임산부 장애인 유공자 국민들 주민등록 통장사본 금상 은상 동상 대상 장려상 우수상 최우수 안건 의안 설명 정관 조례 지침 공문 원본 사본 도면 표지 목차 부록 서식 양식 "
    "주간 야간 전체 전부 일부 상세 하단 상단 본문 현장 현황 방문 전화 문자 서면 구두 유선 우편 팩스 이메일 홈페이지 고객 직원 임원 위원 강당 옥상 안내 공지 전무 상무 이사 주임 과장 부장 차장 사장 대표 원장 소장 국장 실장 "
    "반장 조장 팀장 교수 교사 강사 간사 총무 회장 의장 심사 정산 수정 변경 신규 기존 정상 이상 양호 불량 적합 유효 무효 성공 실패 조회 종례 조례 오전 오후 표창장 감사패 상장 고령자 유가족 주부 학생 남성 여성 성인 소아 지원자 "
    "선생님 안내서 계획서 보고서 명세서 견적서 계약서 확인서 동의서 증명서 의견서 성적표 차량 장비 자재 구내 외부 내부 모두 전원 기타 이하 여기 저기 장소 시간 인원 명단".split())
_RECORD_ENDING = re.compile(r"[시고안신유표공지정조]\S*[령문표증률칙]")


def surname_known(name: str) -> bool:
    from redactor.detection.japanese import _NOT_A_NAME, _NOT_A_SURNAME
    from redactor.detection.korean import _KOREAN_PERSON_COMMON_WORDS, _KOREAN_SURNAMES

    if re.fullmatch(r"[가-힣 ]+", name):
        solid = name.replace(" ", "")
        return (2 <= len(solid) <= 4 and solid not in _KOREAN_PERSON_COMMON_WORDS | _KOREAN_THINGS and not _RECORD_ENDING.fullmatch(solid)
                and not set(name.split()) & (_KOREAN_THINGS | _KOREAN_PERSON_COMMON_WORDS)
                and (solid[:2] in _KOREAN_SURNAMES and len(solid) >= 3 or solid[0] in _KOREAN_SURNAMES or len(solid) == 3 and solid[0] in _RARE_SURNAMES))
    if re.match(r"[一-龯]", name):
        return not set(re.split(r"[ 　]", name)) & (_NOT_A_NAME | _NOT_A_SURNAME)
    return not name.isascii() or looks_distinctive(name)


def _given_characters() -> frozenset[str]:
    from redactor.detection.japanese_names import _GIVEN

    return frozenset(_GIVEN)


def japanese_surname(name: str) -> bool:
    from redactor.detection.japanese_names import _SURNAMES

    return any(name[:n] in _SURNAMES for n in (4, 3, 2)) or bool(re.search(r".[ 　].", name))


def _names(text: str, start: int, value: str, *, sure: bool) -> list[tuple[int, int]]:
    """Each name of "편소이, 제갈윤 (총 2명)"; nothing when most of the line is something else."""
    found, others, at = [], 0, start
    for part in re.split(r"([;,、，/·・|&]|[ ](?:and|и|및|와|과|と)[ ])", value):
        item, lead = re.sub(r"(?<![A-ZА-ЯЁ])\.$", "", part.strip(" \t　")), len(part) - len(part.lstrip(" \t　"))
        here, at = at + lead, at + len(part)
        if len(item) < 2:
            continue
        m = _NAME_SHAPE.match(item)
        name = m.group().rstrip(" 　,/") if m else ""
        words = {w.lower() for w in name.split()}
        latin = bool(re.match(r"[A-ZÀ-ÞĀ-ŽА-ЯЁ]", name))
        if (not m or not _is_name(item) or _STATUS.fullmatch(name) or words & _NOT_PEOPLE or not surname_known(name)
                or latin and not sure and len(name.split()) < 2
                or sure and re.match(r"[一-龯]", name) and not japanese_surname(name)):
            others += 1
            continue
        found.append((here, here + len(name)))
    return found if len(found) > others else []


class NameListDetector:
    name = "name_lists"

    def detect(self, text: str) -> list[TextSpan]:
        people: list[tuple[int, int]] = []
        for m in _HEADING_LINE.finditer(text):
            at, run, blanks = m.end() + 1, [], 0
            while at < len(text) and len(run) < 500:
                end = text.find("\n", at)
                end = len(text) if end < 0 else end
                line = text[at:end]
                if not line.strip():
                    blanks += 1
                    if blanks > 1 or run:
                        break
                    at = end + 1
                    continue
                lead = _BULLET.match(line).end()
                got = _names(text, at + lead, line[lead:], sure=False)
                if not got:
                    break
                run.append(got)
                at = end + 1
            # One bare line under a heading may be anything; a bullet or a second name settles it.
            if len(run) > 1 or run and (len(run[0]) > 1 or re.match(r"\s*(?:[-–—•·・*●○▪]|\(?\d)", text[m.end():m.end() + 6])):
                people += [span for got in run for span in got]
        for m in _HEADING_INLINE.finditer(text):
            people += _names(text, m.start(1), m.group(1), sure=False)
        for m in _ACTION_LABEL.finditer(text):
            value = re.split(r"[ ]/[ ]|[ ]{2,}|\t", m.group(1))[0]
            people += _names(text, m.start(1), value, sure=False)
        people += [m.span(1) for m in _APPROVED_RU.finditer(text)]
        for m in _SIGN_OFF.finditer(text):
            line = m.group(1).strip()
            if _key(line) not in _HEADINGS and len(line.split()) <= 4 and not re.search(r"[.!?。]$", line) and not _SIGNED_BY_A_ROLE.match(line):
                people += _names(text, m.start(1), line, sure=True)
        for pattern in _SPOKEN:
            for m in pattern.finditer(text):
                name = m.group(1)
                if (name.split()[0] in _NOT_ADDRESSED_RU or _OFFICE_RU.match(name) or not _is_name(name) or not surname_known(name)
                        or re.match(r"[一-龯]", name) and not japanese_surname(name) or re.match(r"(?:The|This|That|My|Your|Our|Their|His|Her|It|Today|What|Who|Let|There|Here)\b", name)):
                    continue
                people.append(m.span(1))
        for pattern in (_AFTER_ROLE_RU, _SAYS_RU):
            for m in pattern.finditer(text):
                words = m.group(1).split()
                if not any(_FIRM_RU.match(w) or _OFFICE_RU.match(w) or re.fullmatch(rf"(?i:{_ROLE_RU}){_CASE}", w) for w in words):
                    people.append(m.span(1))
        people += [m.span(1) for m in _SIGNED_BY.finditer(text) if not m.group(1).isascii() and not _PLACE_WITH_ACCENT.match(m.group(1))]
        people += [m.span(m.lastindex) for m in _BESIDE_A_VERB.finditer(text)]
        people += [m.span(1) for m in _HEARD_FROM.finditer(text) if looks_distinctive(m.group(1)) and not _PLACE_OR_TEAM.search(m.group(1))]
        for m in _RELATIVE_JA.finditer(text):
            if m.group(1) in _ONE_CHARACTER_GIVEN or len(m.group(1)) > 1 and m.group(1) not in _NOT_A_GIVEN_JA and set(m.group(1)) <= _given_characters():
                people.append(m.span(1))
        turns = [(m.start(1), m.group(1)) for m in _CHAT.finditer(text)]
        speakers = [span for at, who in turns for span in _names(text, at, who, sure=True)]
        if len(speakers) >= 2 and len(speakers) * 3 >= len(turns) * 2:
            people += speakers
        return [TextSpan(start=a, end=b, text=text[a:b], category=Category.PERSON, confidence=0.88, sources=[Source.STRUCTURE], subtype="name_list")
                for a, b in sorted(set(people))]
