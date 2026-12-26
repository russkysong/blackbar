"""Hurried notes: "tamsin orwell rang", "звонила журба лада", "표대리 반차", "raised by D Achebe", "연락 9988-1234로"."""

from __future__ import annotations

import re

from redactor.detection.first_names import _ALSO_SOMETHING_ELSE
from redactor.detection.japanese_names import _FAMILY, _STARTS
from redactor.detection.korean_names import NAME_ENDING
from redactor.detection.latin_names import _AMBIGUOUS, _known
from redactor.detection.russian import _GIVEN
from redactor.models import Category, Source, TextSpan

_POSTCODE = r"[A-Za-z]{1,2}\d[A-Za-z\d]?[ ]?\d[A-Za-z]{2}"
_SURNAMES_KO = "김이박최정강조윤장임한오서신권황안송류전홍고문양손배백허유남심노하곽성차주우구민진지엄채원천방공함변염여추소석선설마길연위표명기반라왕금옥육인맹제모탁국어은편용도산봉단빙견예"
_TITLES_KO = r"(?:과장|대리|부장|차장|팀장|사원|주임|실장|원장|이사|상무|전무|소장|대표|선생|기사)"
_JUST_WORDS_KO = re.compile(r"(?:주차장|주사원|여기사|연차장|기소장|상소장|국대표|정차장|하차장|고소장|지부장|지원장|공사원|지사원|인사원|신사원|전기사|기대리|인대리|반대표|각대표|국과장|산과장(?!님)|안과장(?!님)|전대표|전원장|전소장|전이사|전부장|인기사|오기사|방대표|여대표|남대표|제대리|구대표|원대표|선대표|공대표|단대표|반원장|단원장|위원장|연구소장|이대표적|조기사|선선생|여선생|남선생|기선생|제선생|소선생|노선생|선사원|단기사|선기사|연기사|추천사원|공공기사|은행장|도선생)")
_GIVEN_HA = r"(?:수하|윤하|세하|건하|태하|도하|시하|선하|민하|은하|준하|유하|채하|승하|서하|주하|동하|정하)"
_PEOPLE: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?<![A-Za-z])(?i:by|driver|insured|manager|against|handler|witness|claimant|patient|tenant|nurse|officer|teacher|pc|dc|sgt|signed|supervisor|employee|contact|spoke (?:to|with)|met with|interviewed)[:,]?[ ]"
               r"([A-Z][ ](?!Company|Group|Team|Level|Class|Grade|Street|Road|Shift|Block|Wing|Ward|Side|Section|Division|Series|Type|Plan|List|Unit|Party|Limited|Ltd|Level|Star|Roads?)[A-Z][a-z]{2,}(?:-[A-Z][a-z]+)?)(?=[ ]?[(,.;:)\n]|[ ](?:against|on|at|and|to|for|from|who|was|is|has|re)\b|[ ]*$)"),
    re.compile(r"(?<![A-Za-z])(?:handler|manager|contact|officer|nurse|by|against|with|from)[:,]?[ ]([A-Z][a-z]{2,14}[ ][A-Z]\.?)(?=[ ]?[;,)\n]|[ ](?:on|at|to|for|who)\b|[ ]*$)"),
    re.compile(r"(?<![가-힣A-Za-z0-9_])([가-힣A-Za-z0-9_]{2,14})[ ]?\((?:닉|닉네임|아이디|ID|별명|별칭)\)"),
    re.compile(rf"(?:連帯保証人|保証人|契約者|借主|貸主|入居者|同居人|申込者?|相続人|債務者|債権者|世帯主|代理人|届出人|所有者)[ 　:：]*({_STARTS}(?:{_FAMILY})[ 　][一-龯々ぁ-んァ-ヶー]{{1,4}})(?=[ 　(（\n]|$)"),
    re.compile(rf"(?<![가-힣])([{_SURNAMES_KO}]{_GIVEN_HA})(?=[ ](?!는|고|며|여|기|지|였|였|게|도록|면|려|나|자)[가-힣]|[^가-힣 ]|(?:님|씨|가|를|의|에게|한테|께)(?![가-힣])|$)"),
    re.compile(rf"(?<![一-龯々])({_STARTS}(?:{_FAMILY})[ 　](?!業者|特別|各|同|全|会社|関係|利用|担当|事業|受注|発注|御中)[一-龯々]{{1,3}}?)(?=看護師|医師|弁護士|さん|様(?!式|子|々)|先生|部長|課長|係長|主任|社長|店長|院長|教諭|氏)"),
    re.compile(r"(?:ふりがな|フリガナ|よみがな|ヨミガナ)[ 　:：]+([ぁ-んー]{2,8}[ 　][ぁ-んー]{1,8}|[ァ-ヶー]{2,8}[ 　][ァ-ヶー]{1,8})(?=\s|[（(]|$)"),
)
# "박부장 결재", "양대리한테"
_WITH_TITLE_KO = re.compile(rf"(?<![가-힣])([{_SURNAMES_KO}]{_TITLES_KO})(?=(?:님)?{NAME_ENDING}?(?![가-힣]))")
# Two syllables that are also a word ("강건", "한결"): a person once someone is spoken to or in charge.
_SHORT_KO = rf"(?<![가-힣])([{_SURNAMES_KO}][건결훈준민솔빈진현혁율찬윤원웅산별참린설호철석섭욱환휘후단담률령겸])"
_SHORT_KO_CUE = re.compile(_SHORT_KO + r"(?=(?:에게|한테|께)(?![가-힣])|[ ]?(?:씨|님)(?![가-힣])|[ ]담당자?(?![가-힣])|\([가-힣]{2,3}\)(?:에게|한테))")
_SHORT_KO_WORDS = frozenset("이건 이별 이후 최후 최단 정산 정설 정석 정담 정령 강설 강철 강단 강령 조건 조산 조석 장단 장담 장원 임진 한참 오결 오찬 오산 오후 서산 신진 신원 신령 황산 황후 안건 안산 송별 송환 전진 전율 전설 전철 전후 전담 고민 고산 고별 고환 고령 고결 고원 문건 문민 문호 문단 양산 배웅 배설 배후 백설 유산 유린 유령 남산 남단 남원 심원 노후 성결 성찬 성별 성령 차원 차별 차후 차단 주산 주석 우호 우산 구별 구호 구석 구단 민원 진단 진원 지진 지휘 지령 채산 원산 천진 천원 방진 방석 변혁 변별 변환 염원 여건 여진 추진 추산 추후 추석 소원 소산 소설 소령 선별 선율 선산 선호 설원 설산 마산 마담 마령 연결 연설 연단 연령 연후 표결 표준 명산 명단 명령 기준 기원 기산 기별 기린 기호 기후 기단 반찬 왕후 금후 금단 인건 인민 인솔 인원 제원 제철 제단 모호 국빈 국산 국호 어원 어린 어휘 편찬 용산 용단 도민 도산 도별 봉건 단결 단호 단단 빙산 예찬 예산 하원 석산 전산 하산 공산 천산 이산 강산 주민 국민 서민 전원 임원 위원 조원 구원 이민 유민 양민 천민 신민 성원 정원 지원 공원 강원 주빈 신호 변호 이호 고객 기민 원민 어민 옥석 보석 명석 공석 좌석 하단 상단 전단 이단 공단 성단 노환 우환 전환 소환 성현 구현 표현 실현 이현 반원 단원 선원 남편".split())
_LOWER_EN = re.compile(r"(?<![\w'’.@/-])([a-z]{3,12})[ ]([a-z]{4,14})(?=[ ](?:rang|called|phoned|emailed|texted|cancelled|canceled|booked|came in|popped in|left a|missed (?:his|her|their|the) app|dropped off|picked up|says|said|asked|wants to|needs to|will call|is coming)\b)")
_NOT_A_SURNAME = frozenset("just also then never always even once twice still already finally again have that this what when with from have said they them been were will would could should here there back later today yesterday".split())
_LOWER_RU = re.compile(
    rf"(?i:(?<![а-яё])(?:звонил[аи]?|приходил[аи]?|написал[аи]?|приехал[аи]?|передал[аи]?|заходил[аи]?|просил[аи]?|обратил(?:ся|ась)|клиентк?а?|пациентк?а?|записал(?:ся|ась)))[ ]"
    rf"((?!мам|пап|т[её]т|дяд|наш|эт[аои]|сам|опять|снова|что|по |от |из )(?:[а-яё]{{3,16}}[ ](?i:{_GIVEN})|(?i:{_GIVEN})[ ][а-яё]{{3,16}}(?:ова|ев|ова|ева|ин|ина|ко|ук|юк|ян|ский|ская|ов)))(?![а-яё-])")
_REST: tuple[tuple[re.Pattern[str], Category], ...] = (
    (re.compile(r"(?:保険(?:証)?番号|被保険者番号|記号番号|証番号|会員番号|受付番号|管理番号)(?:[（(][^（()）\n]{1,16}[)）])?[ 　]*(?:は|が|[:：])?[ 　]*(\d{6,12})(?!\d)"), Category.ID),
    (re.compile(r"(?m)^[ \t]*((?!(?:19|20)\d\d(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01]))\d{8})(?=[（(][^\n（(]{2,30}[)）][ \t]*$)"), Category.ID),
    (re.compile(r"(?i:(?<![a-z])(?:micro)?chip(?:ped)?(?:[ ](?:no\.?|number|id))?|칩[ ]?번호|동물등록번호|マイクロチップ(?:番号)?|чип)[ ]?[:：#№]?[ ]?(\d{15}|\d{3}[ -]\d{4}[ -]\d{4}[ -]\d{4})(?!\d)"), Category.ID),
    (re.compile(r"@[A-Za-z0-9.-]{3,60}[ ,;/|-]{1,3}(?:x|ext\.?[ ]?)(\d{3,5})(?!\d)"), Category.PHONE),
    (re.compile(r"(?<![\d-])(\d{3,4}-\d{4})(?=(?:으)?로[ ]?(?:회신|전화|연락|문자|콜백|주세요|부탁))"), Category.PHONE),
    (re.compile(rf"(?<![\w./-])(\d{{1,4}}[a-z]?[ ](?:[a-z]+[ ]){{1,3}}(?:street|st|road|rd|close|cl|lane|ln|avenue|ave|drive|dr|court|ct|crescent|cres|gardens|gdns|terrace|place|pl|way|grove|mews|hill|walk|row|square|sq)[ ,]+(?:[a-z]+[ ,]+){{0,2}}{_POSTCODE})(?![\w-])"), Category.ADDRESS),
    (re.compile(r"(?<![а-яёА-ЯЁ])((?:ул|пр|пр-т|пер|наб|бул|улица|проспект|переулок)\.?[ ][а-яё]{3,}(?:[ ][а-яё]{3,})?[ ,]+(?:д|дом)\.?[ ]?\d{1,4}[а-я]?(?:/\d+)?(?:[ ,]+(?:к|корп|корпус|стр)\.?[ ]?\d+)?(?:[ ,]+(?:кв|квартира)\.?[ ]?\d+)?)(?![\wа-яё])"), Category.ADDRESS),
)


class QuickNoteDetector:
    name = "quick_notes"

    def detect(self, text: str) -> list[TextSpan]:
        found = {(*m.span(1), Category.PERSON) for rule in _PEOPLE for m in rule.finditer(text)}
        found |= {(*m.span(1), category) for rule, category in _REST for m in rule.finditer(text)}
        found |= {(*m.span(1), Category.PERSON) for m in _WITH_TITLE_KO.finditer(text) if not _JUST_WORDS_KO.match(text, m.start(1))}
        for name in {m.group(1) for m in _SHORT_KO_CUE.finditer(text)} - _SHORT_KO_WORDS:
            found |= {(*m.span(), Category.PERSON) for m in re.finditer(rf"(?<![가-힣]){name}(?=(?:님|씨)?{NAME_ENDING}?(?![가-힣]))", text)}
        for m in _LOWER_EN.finditer(text):
            if m.group(1) in _known() and m.group(1) not in _ALSO_SOMETHING_ELSE and m.group(1) not in _AMBIGUOUS and m.group(2) not in _NOT_A_SURNAME:
                found.add((m.start(1), m.end(2), Category.PERSON))
        found |= {(*m.span(1), Category.PERSON) for m in _LOWER_RU.finditer(text)}
        return [TextSpan(start=a, end=b, text=text[a:b], category=c, confidence=0.82, sources=[Source.STRUCTURE], subtype="name_list" if c is Category.PERSON else None)
                for a, b, c in sorted(found, key=lambda f: f[:2])]
