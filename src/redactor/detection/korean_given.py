"""Korean names in plain prose, known by a common surname and a common given name.

"표지훈이 연락하였다" has no title, label or role beside it. Both halves being
common names, with a particle or the end of the word after them, is enough.
"""

from __future__ import annotations

import re

from redactor.detection.korean_names import NAME_ENDING

_SURNAMES = "김이박최정강조윤장임한오서신권황안송전홍유류고문양손배백허남심노하곽성차주우구민진지엄채원천방공현함변염여추도소석선설마길연위표명기반라나왕금옥육인맹제모탁국은편용"
_COMMON = frozenset(
    # Without a title or a role beside them these were passed over.
    "영준 은재 영환 영은 영선 경준 경훈 경은 경진 병훈 재형 재경 동민 동준 동희 동영 정남 미희 미진 미옥 미애 수호 수철 수완 지애 지철 선호 성철 성아 성애 소현 소진 태수 준표 준범 준상 승기 승욱 승택 기석 기웅 민철 민식 민기 민형 "
    "윤식 윤기 윤영 윤선 유현 유민 창석 광희 광일 광진 광훈 용민 용훈 용희 용식 인경 인선 효빈 예슬 예빈 예림 영길 경옥 경순 병국 병찬 재덕 재연 상범 동윤 순영 명호 명철 은석 은옥 혜승 현도 준혜 준용 승범 승빈 승표 승태 승보 기남 "
    "기완 기환 민채 민상 민욱 민태 민섭 윤진 윤태 윤환 창배 창열 종구 용주 인태 인욱 효상 예담 도연 도균 세희 세민 우현 우철 우영 원철 원빈 원태 형주 가영 가현 나현 나경 다혜 보미 보현 보연 서현 서경 아연 연경 향미 향란 흥수 "
    # Born from about 1990 on.
    "요한 민준 서준 도윤 예준 시우 하준 주원 지호 지후 준우 준서 도현 건우 현우 우진 지훈 선우 서진 유준 연우 은우 민재 현준 시윤 정우 이준 승우 승현 준혁 "
    "지환 승민 시후 지우 유찬 준영 진우 민성 수현 재윤 시현 동현 한결 재원 민우 재민 은찬 윤우 시원 민찬 지안 시온 성민 준호 승준 성현 재현 현서 지원 "
    "태윤 민규 태민 태현 규민 하민 성준 정민 윤호 예성 민혁 지성 준수 은호 도훈 동욱 우빈 지한 도영 재훈 예찬 상현 민석 건호 태양 태훈 민호 찬영 준희 "
    "서연 서윤 지민 하은 하윤 윤서 민서 채원 수아 지아 지유 은서 다은 예은 지윤 소율 예린 수빈 소윤 예원 채은 유진 윤아 유나 가은 시은 예서 서영 수민 민지 "
    "아린 주아 하린 예나 다인 연서 서아 유주 아윤 서하 다연 나은 시아 지은 채윤 서희 윤지 세아 민아 나연 소은 채린 다현 지현 지수 예진 "
    "수진 혜원 소연 혜린 은채 승아 가연 유빈 태희 규리 하영 예지 은지 수연 보민 나윤 소희 민주 혜진 지영 유정 채영 현지 은영 다영 정은 주은 고은 효주 "
    "나영 세은 소민 지연 희진 다빈 하람 이안 로아 라온 가온 은율 하율 서율 나율 이든 다온 해린 "
    # Born from about 1960 to 1990.
    "성호 영수 영호 영철 정호 진호 동훈 상훈 정훈 성훈 승훈 재호 경호 종현 창민 상민 경민 병철 종수 창수 광수 상철 정환 기현 성진 상우 재성 재영 "
    "영진 정수 현수 동수 진수 경수 민수 철수 영재 용준 재혁 동혁 상혁 준석 현석 인호 진혁 창호 대호 태호 용호 기훈 영훈 종훈 진영 성우 승환 재환 태영 동건 "
    "기태 기범 상준 원석 우석 정석 형준 형석 영민 종민 재우 상욱 정욱 성욱 진욱 현철 병호 승호 태경 태준 동원 동진 동규 동호 창훈 종호 용수 덕수 만수 "
    "은정 은주 은경 은희 은숙 미경 미숙 미선 미영 미정 미란 미연 경희 경숙 경미 경아 경애 영희 영숙 영미 영애 영란 영주 정희 정숙 정아 정미 정애 정현 정윤 "
    "현정 현주 현숙 현미 현아 현진 현경 수정 수경 수미 수영 수희 지혜 지선 지숙 지희 혜경 혜숙 혜영 혜정 혜선 혜미 혜림 윤정 윤희 윤미 윤주 윤경 선영 선희 "
    "선미 선아 선주 선경 희정 희경 희영 희선 주연 주희 주영 주현 주미 소영 소정 민정 민희 민경 민영 보영 보경 보람 아영 아름 아람 유미 유경 유리 연희 연주 연정 연숙 "
    "진희 진경 진주 진아 진숙 성희 성은 성미 성숙 명희 명숙 명자 명순 춘자 춘희 순자 순희 순옥 순덕 정자 정순 정옥 영자 영순 영옥 옥순 옥자 옥희 말순 복순 금순 금자 "
    "미자 경자 종숙 인숙 인영 인혜 상희 상미 재희 재은 태연 효정 효진 효선 슬기 새롬 나래 초롱 하나 "
    "종필 상진 상호 상수 상규 상원 상윤 기영 기철 기호 기정 병수 병욱 병준 병규 병희 봉수 용석 용진 용태 용환 용철 재석 재용 재철 재홍 재일 재근 창현 창욱 창준 창식 "
    "만식 춘식 영식 경식 문식 대식 태식 원식 광호 광석 광현 광식 광민 덕배 두식 두현 남수 남규 문수 문호 학수 홍식 홍석 홍준 희수 희준 희석 희성 세훈 세준 세현 세영 "
    "세진 한솔 한별 한빛 한준 해성 해준 해진 해인 형우 형민 형진 효준 효민 효성 도경 도형 도진 도준 강민 강현 강호 규현 규진 규호 규석 규태 근영 근호 건희 건영 승연 승희 "
    "승원 승재 승철 승혁 승용 승주 승혜 시영 시연 시형 원준 원호 원영 원희 유석 유성 윤석 윤성 윤재 윤혁 윤수 윤상 은혜 은미 은선 은아 은진 은성 은수 은비 은별 "
    "인철 인수 인규 인석 인성 일우 일환 자영 정연 정훈 정인 정혜 정임 정란 정원 정규 정국 정식 정근 제현 종석 종우 종혁 종원 종철 종성 종대 종태 종윤 주형 주호 주성 주혁 "
    "준기 준모 준형 준규 준환 준태 중현 중기 지석 지섭 지용 지웅 지헌 지효 지나 지명 진석 진성 진규 진형 진환 진태 진원 진서 진솔 찬우 찬호 찬민 찬희 채연 채희 채현 "
    "철민 철호 철우 태성 태우 태원 태진 태환 태형 태균 태규 태일 필립 하경 하늘 하연 하진 혁진 현민 현빈 현승 현영 현욱 현일 현재 현태 현호 현희 혜란 혜리 혜민 혜연 혜윤 "
    "혜인 혜지 혜주 호석 호영 호준 호진 화영 화정 화자 휘재 희연 희원 희재 희주 희철 "
    "오현 은규 은택 은혁 은상 인찬 일섭 재균 재범 재서 재섭 재숙 재순 재억 재욱 재웅 재율 재익 재준 재진 재헌 정범 정용 정웅 정준 정진 정철 정태 정학 정헌 정혁 종규 종균 종근 종덕 종만 종범 종배 종복 종삼 종서 종섭 종순 종엽 종완 종욱 종익 종찬 종택 종학 "
    "종환 종희 주완 주환 주승 준섭 준식 준오 준원 준철 준하 준현 준홍 지광 지완 지욱 지택 지홍 진구 진명 진모 진범 진복 진삼 진선 진섭 진식 진옥 진완 진용 진웅 진철 진헌 창근 창길 창남 창덕 창모 창범 창섭 창엽 창영 창우 창원 창윤 창은 창진 창혁 창환 창희 "
    "채빈 채아 채율 채이 태근 태범 태석 태선 태섭 태순 태완 태용 태욱 태웅 태은 태인 태주 태철 태헌 태혁 태홍 하늬 하랑 하솔 하엘 해광 해근 해민 해숙 해순 해연 해영 해용 해욱 해원 해윤 해정 해철 향숙 향순 혁준 현규 현근 현덕 현만 현묵 현배 현범 현복 현선 "
    "현섭 현성 현순 현식 현용 현웅 현응 현익 현종 현중 현찬 현택 현화 형근 형모 형미 형배 형복 형선 형섭 형숙 형순 형욱 형원 형종 형철 형택 형환 호근 호용 호윤 호철 홍규 홍근 홍민 홍철 화숙 효경 효근 효기 효린 효섭 효숙 효순 효승 효신 효연 효영 효원 효은 "
    "효재 효종 효중 효찬 효철 ".split())
# Native words given as names: "변여름", "동노을", "시다온".
_NATIVE = frozenset(
    "여름 겨울 가을 노을 하람 두리 다온 강산 아름 새롬 이슬 구슬 한울 누리 하늘 초록 푸름 샛별 은별 한별 나리 송이 진솔 미르 해솔 은솔 다솔 예솔 한솔 해나 루리 도담 다래 달래 가람 벼리 아라 아람 "
    "단비 은비 태리 주안 노아 로운 하온 시안 이솔 라희 라율 지율 하랑 새봄 봄이 한빛 은빛 새별 윤슬 해든 라온 가온 로이 슬기 보람 한결 초롱 나래 바름 든솔 솔비 새빛 여울 온유 이든 이룸 다올".split())
# "한여름" is midsummer, "금강산" a mountain, "이가을" often a missing space.
_NATIVE_WORDS = frozenset("한여름 한겨울 한가을 한아름 금강산 이여름 이겨울 이가을 이하늘 이강산 이노을 이한결 안구슬 전누리 온누리 진보람 큰보람 문고리 개나리 단다래 이슬기 유리구 맹한결".split())
# Surnames few people have. Only a name that is nothing but a name counts behind them.
_FEW_HAVE = "시상감동복위갈견경계국궁단대돈두등류매묵미방범봉부비빈빙사삼소순승아야어여예오옹운음자제좌종창초춘탄태판팽편평포풍피필호화환황후흥가간강교근내뇌누도독란량려렴뢰림만망모목묘"
# Nouns that, with the particle 은 behind them, look like a name: "여성은", "표정은", "공지은".
_NOUN_BEFORE_EUN = frozenset(
    "여성 남성 구성 원성 정성 양성 조성 천성 인성 고성 명성 반성 편성 음성 이성 표정 안정 우정 공정 여정 심정 지정 선정 설정 조정 추정 주정 고정 임정 일정 인정 이정 "
    "금성 위성 지성 진성 전성 우성 왕성 오성 연성 백성 장성 심성 용성 민정 서정 용정 원정 장정 가정 감정 규정 과정 수정 측정 확정 부정 긍정 공성 특성 습성 품성 감성 관성 탄성 "
    "장소 주소 공지 소지 유지 정지 편지 의지 금지 방지 여지 반지 이지 공주 여주 양주 전주 진주 원주 우주 제주 이주 문서 유서 조서 양서 명예 노예 안경 배경 변경 지하 이하 인하 "
    "전하 표시 공시 도시 지시 명시 제시 전시 유효 이다 변수".split())
# Other words of three syllables with the same shape.
_WORDS = frozenset(
    "원하나 설하정 이태리 우주선 유람선 이재민 기준율 전신환 고용주 이태원 조정자 진정인 현대식 추진용 추종만 지지원 지지한 지지만 안정국 정상태 현상태 전기수 이용기 이용수 주도로 신기호 유기호 이기호 전기용 전기환 주기환 고요한 주요한 소요한 추요한 정정은 선정국 우정국 유태인 고정용 안정용 지정용 조정용 국민성 국민경 국정원 고정자 구해준 노동수 소재일 여인숙 방정식 고지용 방지용 유지용 편지나 유지나 선지나 금지한 소지한 유지한 인지한 정지한 진지한 차지한 명해진 심해진 엄해진 강해진 편해진 "
    "명하진 변하진 원하진 전하진 정하진 강하진 선하진 길하나 나하나 은하나 선하나 지하나 기하나 금현재 이현재 하현재 "
    "진단비 집단비 한송이 대가람 시민혁 변두리 송두리 자라온 진달래 초겨울 초여름 아시안 고아라 모로아 독서율 금단비 자유주 삼아라 미나리 오나리 "
    "정해진 전해진 변해진 유효성 유해성 위해성 고유성 소유주 이정도 고정수 공정수 주정수 지지율 전지역 구성원 조경수 변경수 방문수 주문수 이용수 진정수 임대호 전기호 공동원 공동주 선지원 전지원 구지원 "
    "소수민 우수현 유효정 주민희 전세영 전화영 진화영 정기영 지하경 연하장 우주선 원주민 전주민 양주민 제주민 이주민 여주민 유주민 이재민".split())
# Everyday words: a name only after a surname that is not a word itself.
_WORD_AND_GIVEN = frozenset(
    "경남 재림 정선 미주 미라 수지 혜성 선화 성수 성일 성경 소라 승진 기성 기준 민선 유라 유림 유선 종국 영국 영화 상태 동근 영덕 용기 인식 인환 정화 형수 주석 보라 연수 하정 가희 광복 기수 기택 재선 재규 명수 우식 원일 연지 세라 지만 도원 용운 용일 종기 종화 창기 은철 상은 상균 유승 인범 한나 현기 현상 동석 동환 동철 영배 흥식".split())
_AFTER = rf"(?={NAME_ENDING})"
_NAME = re.compile(rf"(?<![가-힣])([{_SURNAMES}])([가-힣]{{2}}){_AFTER}")
_CLEARLY_A_PERSON = re.compile(
    r"[ \t]*(?:씨|님|선생|교수|과장|부장|대리|차장|팀장|사원|주임|이사|대표|변호사|의사|간호사|환자|학생|고객|에게|께|한테|께서)")


# Given names that are everyday words too, so "수정이", "지원이" and "정도이" stay.
_ALSO_WORDS = frozenset(
    "지원 수정 영재 지수 정수 시원 수영 미정 인수 지성 자영 진주 경주 정원 재원 수원 동원 상호 동호 상수 동수 경우 고은 하나 나래 초롱 슬기 아름 보람 한결 태양 하늘 가온 라온 "
    "다온 이안 선미 상미 정인 정연 정근 정식 정국 정규 정훈 정환 정석 원석 원희 원호 유리 유성 유정 유주 은하 은행 소연 소희 소정 소민 상원 상진 상현 상준 기정 기호 기영 "
    "재정 재현 재은 재일 재근 현지 현상 현철 현재 현대 현수 현주 현숙 현정 현진 주연 주호 주성 주형 주미 주희 진수 진상 진영 진원 진서 진실 진성 진태 대호 대식 동욱 동규 동진 "
    "동현 성미 성장 성은 성진 성숙 성현 시영 시연 시형 시현 시은 시후 문호 문식 문수 가은 가연 고영 나은 나영 나연 다은 다영 다연 다인 도경 도형 도진 도원 도현 도영 도준 도윤 "
    "서진 서연 서영 세영 세현 세아 세은 연희 연정 연주 연서 연우 영주 영남 영호 영상 영미 영식 영원 용수 용기 우진 우석 우현 의정 인성 인영 인규 인석 인호 일우 일환 자자 전원 "
    "제현 종대 종수 종태 종성 종철 종종 준수 준비 준서 중기 중현 지나 지명 지석 지영 지용 지우 지은 지현 지효 지후 창수 창고 창호 창식 철수 태도 태석 태우 태호 필립 하경 하연 "
    "하진 하율 학수 해인 해성 해진 형식 혜원 혜성 홍석 화자 화정 효성 효정 휘재 희망 희석 희원 희성 민주 민원 민지 민호 만수 만식 명자 명순 미성 미소 미연 미경 미자 병호 병기 "
    "보영 보경 봉수 상규 상우 상욱 상희 선주 선경 선영 선희 선아 선우 수연 수현 수진 수빈 수민 수미 수희 수아 수경 순자 순희 순옥 승주 승리 승원".split())
# "이로운", "금이든" and "방송이" are an ending or a particle behind a noun.
_ENDS_LIKE_GRAMMAR = frozenset("로운 로이 이든 송이 봄이".split())
_MODERN = frozenset(
    "민준 서준 도윤 예준 하준 주원 지후 준우 건우 은우 민재 현준 시윤 윤우 민찬 지안 재윤 유찬 태윤 규민 하민 예성 민혁 훈민 도훈 찬영 하은 하윤 윤서 채원 지유 은서 지윤 소율 예린 소윤 예원 채은 윤아 예서 "
    "아린 하린 예나 유주 아윤 채윤 윤지 채린 혜린 규리 보민 나윤 로아 은율 서율 나율 해린 태오 예담 동석 동건 재혁 성민 민석 상훈 성훈 영숙 미숙 정희 춘자 광수 영호 승현 정우".split())
_CALLED = re.compile(
    r"(?<![가-힣])([가-힣]{2})(?=이(?:가|는|를|랑|네|도|한테|에게|의)(?![가-힣])|이[ \t](?:엄마|아빠|어머니|아버지|할머니|할아버지|누나|언니|형|오빠|동생|친구|번호|폰|생일|전화|선생님|담임|반)|[아야][,!~?.](?!\S))")
_FIRST_NAME_SSI = re.compile(r"(?<![가-힣])([가-힣]{2})[ ]?씨(?=[^가-힣]|한테|에게|가|는|를|랑|도|와|께|의|네|$)")
# "하나님" and "한울님" are God.
_FIRST_NAME_NIM = re.compile(r"(?<![가-힣])(?!(?:하나|한울|하늘)님)([가-힣]{2})[ ]?님(?=[^가-힣]|께|이|은|을|의|과|와|도|만|한테|에게|들|입니|$)")
_SURNAME_AND_RANK = re.compile(
    r"(?<![가-힣])([김박최강윤장임오권황안송류홍문손배백허남심노곽차민엄채])[ \t]?(?=(?:과장|부장|차장|대리|팀장|실장|원장|교수|선생|사장|변호사|이사|주임|간호사|기사|사모)님)"
    r"|(?<![가-힣])([김박최강윤임권황송홍손배허심곽엄채정조서유])[ \t](?=(?:과장|부장|차장|대리|팀장|실장|원장|교수|변호사|사장|주임)(?:이|가|은|는|을|를|의|과|와|도|에게|께서|께|한테)?(?![가-힣]))")


def familiar_names(text: str) -> list[tuple[int, int]]:
    """"지훈아", "민준이는", "김 과장님": how a chat or an e-mail names people."""
    out = [m.span(1) for m in _CALLED.finditer(text) if m.group(1) in _COMMON and m.group(1) not in _ALSO_WORDS]
    out += [m.span(1) for rule in (_FIRST_NAME_SSI, _FIRST_NAME_NIM) for m in rule.finditer(text) if m.group(1) in _COMMON | _NATIVE | _MODERN]
    return out + [m.span(1 if m.group(1) else 2) for m in _SURNAME_AND_RANK.finditer(text)]


def is_rare_or_native(name: str) -> bool:
    """A native word behind any surname, or a rare surname before a name that is no other word."""
    if len(name) != 3 or name in _NATIVE_WORDS or name in _WORDS:
        return False
    surname, given = name[0], name[1:]
    if given in _ENDS_LIKE_GRAMMAR:
        return surname in "김박최정강윤장임한권황안홍" and name != "정로이"
    return given in _NATIVE and surname in _SURNAMES + _FEW_HAVE or surname in _SURNAMES + _FEW_HAVE and given in _MODERN


# "석이든은", "최송이가": nobody writes a second particle onto a particle.
_SECOND_PARTICLE = re.compile(r"(?:은|는|을|를|의|과|와|가|에게|께|한테)(?![가-힣])")


# "이동한 거리" is a verb and "이미 나" an adverb, but neither takes a particle: "이동한을" is a person.
_NAME_BEFORE_PARTICLE = re.compile(
    rf"(?<![가-힣])[{_SURNAMES}](?:미나|세나|해나|제나|(?:요|도|승|동|준|주|규|정|서|지|재|수|태|시|경|진|세|종|영|병|명|성|창|윤|은|민|기)한)"
    r"(?=(?:이|가|은|는|을|를|의|과|와|에게|한테)(?![가-힣]))")
_NOT_BEFORE_PARTICLE = frozenset("세미나 장세나 유기한 무기한 주기한 공서한 임기한 고요한 주요한 소요한 남북한 신기한".split())


_VERB = re.compile(r"(?:변경|이용|지정|이동|조정|수정|규정|한정|안정|전진|인정|선정|제정|고정|이수|주도|강요|주장|추진|진행|양도|이해|공유|차용|구매|주문|신청|연체|문의|방문|신고|고용|임차|제안|제출|사용)[한할된될]$")
_GIVEN_HAN = re.compile(r".(?:요|도|승|동|준|주|규|정|서|지|재|수|태|시|경|진|세|종|영|병|명|성|창|윤|은|민|기)한$")


_NEVER_A_NAME = re.compile(r"(?:변경|이용|지정|구매|주문|신청|연체|문의|방문|신고|이수|진행|양도|사용|제출|주요|고요|공유)한$")


def is_verb_form(name: str, *, sure: bool = False) -> bool:
    """"변경한 고객" is a customer who changed something; 이승한 is a name, though 이승 is a word."""
    from redactor.detection.korean_vocab import is_word

    if len(name) != 3 or name[2] not in "한할된될":
        return False
    if sure or _NEVER_A_NAME.match(name):
        return bool(_NEVER_A_NAME.match(name))
    return bool(_VERB.match(name)) or not _GIVEN_HAN.match(name) and name[1:] not in _COMMON and name[1:] not in _NATIVE and is_word(name[:2])


def _is_noun_and_particle(text: str, m: re.Match[str]) -> bool:
    """"여성은": 은 can only be the particle when nothing is written onto it."""
    name = m.group()
    return name[2] == "은" and name[:2] in _NOUN_BEFORE_EUN and not "가" <= text[m.end():m.end() + 1] <= "힣"


_RARE_NAME = re.compile(rf"(?<![가-힣])[{_SURNAMES}{_FEW_HAVE}][가-힣]{{2}}{_AFTER}")


# "단말 공유나 기타 …": "sharing or other …". Before a particle it is a name again.
_NOUN_OR = re.compile(r"(?:공유나|상해나|배제나|전지나)[ \t]+[가-힣]")


# A surname with two syllables that given names are made of, and no such word: "신명준 전달 완료".
# 신 closes an honorific as often ("고인께서 남기신").
_NAME_SHAPED = re.compile(
    r"(?<![가-힣])[김이박최정강조윤장임한오서신권황안송류전홍고문양손배백허유남심노하곽성차주우구민나진지엄채원천방공현함변염여추소석선설마길연위표명]"
    r"[가강건경광규기나남다대도동두란래명무문미민범병보상서석선성세소수승시신아연영예용우원유윤은의이인일재정종주준지진찬창채철태하한해현형혜호홍효희]"
    r"[겸경관광구국권규균근기길남덕란람령린림미민배범별복봉빈상석선섭성솔수숙순슬승식아안연열영옥온완용우욱웅원유윤율은인일자재정제조종주준진찬창천철태필하학한헌혁현협형혜호홍환훈휘희]" + _AFTER)


def common_names(text: str) -> list[tuple[int, int]]:
    from redactor.detection.korean_vocab import is_word, unfamiliar

    out = [m.span() for m in _RARE_NAME.finditer(text) if is_rare_or_native(m.group())
           and not _is_noun_and_particle(text, m)
           or m.group()[1:] in _ENDS_LIKE_GRAMMAR and m.group() not in _WORDS and _SECOND_PARTICLE.match(text, m.end())
           or m.group()[1:] in _NATIVE and _CLEARLY_A_PERSON.match(text[m.end():])]
    out += [m.span() for m in _NAME_BEFORE_PARTICLE.finditer(text) if m.group() not in _NOT_BEFORE_PARTICLE]
    out += [m.span() for m in _NAME_SHAPED.finditer(text) if unfamiliar(m.group()) and m.group() not in _WORDS and not is_verb_form(m.group())
            # "공지은": a noun and a particle.
            and not (m.group()[2] in "은인일하" and (is_word(m.group()[:2]) or m.group()[:2] in _NOUN_BEFORE_EUN)
                     or m.group()[2] == "하" and text[m.end():m.end() + 1] in tuple("고며면지나는여도자니기") or _is_noun_and_particle(text, m))]
    for m in _NAME.finditer(text):
        if m.group(2) not in _COMMON and not (m.group(1) in "김박최윤임" and m.group(2) in _WORD_AND_GIVEN and m.group() not in _WORDS):
            continue
        name = m.group()
        doubtful = name in _WORDS or name[1:] in _ENDS_LIKE_GRAMMAR or _is_noun_and_particle(text, m) or bool(_NOUN_OR.match(text, m.start()))
        if doubtful and not _CLEARLY_A_PERSON.match(text[m.end():]):
            continue
        out.append(m.span())
    return out
