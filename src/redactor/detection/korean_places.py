"""Korean addresses as people write them: without the province, by lot number, down to the flat."""

from __future__ import annotations

import re

from redactor.models import Category, Source, TextSpan

_PROVINCE = (
    r"(?:(?:서울|부산|대구|인천|광주|대전|울산|세종)(?:특별자치시|특별시|광역시|시)?|경기도?|강원(?:특별자치도|도)?|"
    r"제주(?:특별자치도|도)?|전북특별자치도|[충전경][청라상][남북]도|[충전경][남북])"
)
_S = r"[ \t]+"
_CITY = r"[가-힣]{1,3}시"
_DISTRICT = r"[가-힣]{1,4}[구군]"
_TOWN = r"[가-힣]{1,5}\d?[읍면]"
_VILLAGE = r"[가-힣]{1,5}(?:\d{1,2}(?:[·,.]\d{1,2})*)?(?:동|리|가)"
_AREA = (
    rf"(?:{_PROVINCE}{_S}(?:{_CITY}{_S})?(?:{_DISTRICT}{_S})?|{_CITY}{_S}(?:{_DISTRICT}{_S})?|{_DISTRICT}{_S})"
)
# "3개 구간" or "12곳" counts things; a house number is not followed by a counter.
_HOUSE = (
    r"\d{1,4}(?:-\d{1,4})?(?![\d.,]*\d)"
    r"(?![ \t]?(?:개|명|곳|건|회|일|월|년|원|차|시간|분|%|퍼센트|대[ \t]|인[ \t]|배|억|만|천|조|항|호선|번째|km|m\b|㎡|평|필지|세대|가구|"
    r"여[ \t]|종|가지|단계|층[ \t]?(?:규모|건물)))"
)
_ROAD = rf"(?:[가-힣]{{1,10}}\d{{0,3}}[가-힣·]{{0,6}}(?:대로|(?<!으)로|길))(?:[ \t]?\d{{1,4}}(?:번|가|나|다|라|마|바|사)?길)?[ \t]*{_HOUSE}"
_LOT = rf"{_VILLAGE}{_S}(?:산[ \t]?)?{_HOUSE}(?:[ \t]?번지)?"
_BUILDING = (
    r"[가-힣A-Za-z0-9]{1,14}(?:아파트|빌라|빌딩|오피스텔|타워|맨션|주택|연립|하이츠|자이|푸르지오|래미안|힐스테이트|상가|센터|프라자|플라자|캐슬|파크|e편한세상)"
)
_FLAT = (
    r"(?:제?(?:\d{1,4}|[가-하A-Z])동[ \t]*(?:제?\d{1,3}층[ \t]*)?제?\d{1,5}호|(?:지하[ \t]?|B)?\d{1,3}층(?:[ \t]*제?\d{1,5}호)?|"
    r"제?[B]?\d{1,5}호|\d{1,4}동(?![가-힣]))"
)
_TAIL = (
    rf"(?:[ \t]*\([가-힣0-9]{{1,8}}(?:동|리|가)(?:[ \t]*,[ \t]*[가-힣A-Za-z0-9 ]{{2,20}})?\))?"
    rf"(?:[ \t]*,?[ \t]*{_BUILDING}(?![가-힣]))?(?:[ \t]*,?[ \t]*{_FLAT})?"
    rf"(?:[ \t]*\([가-힣0-9]{{1,8}}(?:동|리|가)(?:[ \t]*,[ \t]*[가-힣A-Za-z0-9 ]{{2,20}})?\))?"
)
_ADDRESS = re.compile(
    rf"(?<![가-힣])({_AREA}(?:{_TOWN}{_S})?(?:(?:{_VILLAGE}{_S})?{_ROAD}|{_LOT}){_TAIL})"
)
# "앞으로 3", "별도로 2": adverbs that end the way a road name does.
_ADVERB = re.compile(
    r"[ \t](?:별도|추가|새|서|바|따|대체|실제|그대|최초|임의|자체|전체|개별|최대|최소|평균|주|별개|공동|단독|상호|"
    r"도|경|진|통|항|선|철|수|활주)로[ \t]*\d")
_NOT_A_CITY = re.compile(r"^(?:다|역|즉|잠|동|일|당|임|필|표|제|명|예|지|고|실|게|개|전|중|반드|무작|감|응|접|출|행)시[ \t]")
_NOT_A_DISTRICT = re.compile(r"^(?:요|청|연|신|친|도|기|지|입|출|비상|배|욕|촉|가|문|탐|강|항|복|야|축|농|전|당|탁)구[ \t]")


def places(text: str) -> list[TextSpan]:
    out = []
    for m in _ADDRESS.finditer(text):
        found = m.group(1)
        if _ADVERB.search(found) or _NOT_A_CITY.match(found) or _NOT_A_DISTRICT.match(found):
            continue
        out.append(TextSpan(start=m.start(1), end=m.end(1), text=found, category=Category.ADDRESS,
                            confidence=0.9, sources=[Source.STRUCTURE]))
    return out
