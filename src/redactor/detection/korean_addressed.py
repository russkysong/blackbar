"""Korean people and numbers that the words around them give away.

Names here are not limited to the usual surnames: "뇌만근님" and "보낸 사람: 해소주"
leave no doubt that a person follows, however rare the name.
"""

from __future__ import annotations

import re
from collections import Counter

from redactor.detection.korean_names import _COMPOUND_SURNAMES, NAME_ENDING
from redactor.detection.korean_vocab import is_word, unfamiliar
from redactor.models import Category, Source, TextSpan

_COMPOUND = "(?:" + "|".join(sorted(_COMPOUND_SURNAMES | {"황목", "서문", "소봉", "등정", "어금", "망절", "강전", "동방"})) + ")"
_NAME = rf"({_COMPOUND}[가-힣]{{1,2}}|[가-힣]{{3}})"
_GAP = r"[ \t]"
_PARTICLE = r"(?:에게서|에게|께서|께|으로부터|으로|은\(는\)|이\(가\)|은|는|이|가|을|를|의|과|와|도)"
_STOP = r"(?=[\s,.(/:;\])·]|$)"

# Who a letter, form or call centre talks about.
_ROLE = (
    r"(?:환자|서약자|서약인|서명자|양도인|양수인|발주자|수급인|도급인|추천인|동의자|제보자|진술인|고객|회원|신청인|신청자|요청자|요청인|원고|피고|피고인|피보험자|보험계약자|보험수익자|계약자|채권자|채무자|매도인|매수인|임대인|임차인|"
    r"의뢰인|대리인|변호인|상대방|피해자|가해자|피의자|용의자|목격자|고소인|피고소인|참고인|증인|운전자|소유자|소유주|수신인|발신인|납세자|수혜자|수익자|보호자|"
    r"대상자|수취인|예금주|명의자|명의인|사용자|작성자|상담자|피상담자|기안자|결재자|보고자|검토자|승인자|인계자|인수자|예약자|방문자|접수자|"
    r"담당자|책임자|관리자|담당의|주치의|담당|학생|학부모|수강생|교육생|직원|사원|부서원|교사|교수|강사|의사|간호사|약사|변호사|법무사|세무사|노무사|"
    r"상담원|상담사|조사관|조사역|사무관|주무관|수사관|요원|기사|엔지니어|설계사|당사자|본인|위임인|수임인|위탁자|수탁자|후견인|"
    r"팀장|부장|과장|차장|대리|실장|원장|대표|대표자|귀하|운행자|채용자|승인권자|문의자|공탁자|피공탁자|대출자|지원자|당첨자|식별자|가입자|팀원|동료|전문의|"
    r"담당관|담임교사|지도교사|담임|위원|위원장|노무자|근로자|상속인|피상속인|보증인|연대보증인|수검자|입사자|퇴사자|심사역|치료사|정비사|공무원|보행자|제출인|승객|탑승자|주민|입주자|세대주|배우자|자녀|아들|딸|남편|아내|부친|모친)")
_TITLE = (
    r"(?:고객|회원|환자|사원|주임|대리|과장|차장|부장|팀장|실장|이사|상무|전무|대표|원장|소장|교수|강사|교사|선생|학생|학부모|간호사|의사|변호사|"
    r"법무사|세무사|상담원|상담사|조사관|조사역|사무관|주무관|수사관|담당자|부서장|기사|매니저|책임|선임|연구원)")
_SPREAD, _SURE, _LIKELY, _BARE = 3, 2, 1, 0
_SPREAD_SURNAMES = "김이박최정강조윤장임한오서신권황안송전홍유고문양손배백허남심노하곽성차주우구민류나진지엄채원천방공현함변염여추도소석선설마길연위표명기반왕금옥육인맹제모탁국어은편용"
_LABEL = (
    r"(?:보낸[ \t]?사람|받는[ \t]?사람|보내는[ \t]?사람|발신인?|수신인?|참조|성명|성함|이름|환자명|고객명|회원명|신청인명|학생명|"
    r"예금주|명의자?|담당|예약자명|교육생명|피공탁자|인적[ \t]?사항|" + _ROLE[3:-1] + ")")

# Words that stand where a name could and are not one.
_NOT_NAMES = frozenset(
    "소견서 의견서 소장이 감정서 "
    "그리고 그러나 그래서 그런데 하지만 따라서 아울러 이어서 그러면 그러니 그렇지 다름이 저희가 우리가 저희는 우리는 성명 이름 성함 주소 제목 내용 날짜 참조 수신 발신 비고 일시 장소 전화 주제 목적 상태 유형 분류 결과 구분 기간 담당 부서 문의 답변 질문 고객 상담 환자 "
    "서약자 서약인 서명자 양도인 양수인 발주자 수급인 도급인 추천인 동의자 제보자 진술인 "
    "주소지 소재지 거주지 근무지 배송지 수령지 발송지 "
    "고객님 선생님 관계자 담당자 책임자 관리자 사용자 이용자 가입자 신청자 신청인 계약자 보호자 학부모 구성원 조합원 임직원 상담원 상담사 조사관 "
    "사무관 주무관 간호사 변호사 법무사 세무사 노무사 회계사 의뢰인 대리인 변호인 피해자 가해자 피의자 피고인 고소인 참고인 운전자 소유자 소유주 "
    "수신인 발신인 납세자 수혜자 수익자 대상자 수취인 예금주 명의자 명의인 작성자 요청자 요청인 상담자 기안자 결재자 보고자 검토자 승인자 인계자 "
    "인수자 예약자 방문자 접수자 수강생 교육생 부서원 부서장 임대인 임차인 매도인 매수인 채권자 채무자 위임인 수임인 위탁자 수탁자 후견인 당사자 "
    "여러분 어머니 아버지 어르신 사모님 사장님 대표님 교수님 팀장님 과장님 부장님 원장님 이사님 본부장 센터장 지점장 매니저 연구원 공무원 경찰관 "
    "소방관 수사관 집배원 배송원 경비원 미화원 관리인 중개인 중개사 감정인 보증인 상속인 피상속 근로자 사업자 사업주 고용주 투자자 거주자 세대주 "
    "전문의 전공의 주치의 담당의 약제사 영양사 물리치 인사팀 총무팀 재무팀 법무팀 개발팀 운영팀 보안팀 영업팀 기획팀 홍보팀 구매팀 시설팀 행정팀 "
    "전산팀 관리팀 지원팀 고객센 교무처 학생처 원무과 총무과 인사과 민원실 상담실 관리실 보안실 행정실 교무실 확인자 처리자 제출자 발급자 수령인 "
    "수령자 배우자 미성년 외국인 내국인 법정대 이해관 비회원 준회원 정회원 서비스 데이터 시스템 프로젝 이메일 연락처 휴대폰 핸드폰 전화번 주민번 "
    "계정명 아이디 비밀번 신분증 면허증 여권번 진료비 치료비 수술비 보험금 보험료 보증금 계약금 대여금 이자율 진단서 신청서 동의서 계약서 청구서 "
    "영수증 증명서 확인서 요청서 통지서 안내문 정보가 정보를 정보는 명의로 명의의 명의가 차량의 차량이 차량을 계좌로 계좌의 계좌가 번호는 번호가 "
    "번호를 상태가 상태는 상태를 기록을 기록은 요청을 요청이 요청에 확인을 확인이 권리를 권리와 의무를 책임을 책임이 과실이 과실을 전원이 전체가 "
    "모두가 모두의 각자의 상호간 쌍방의 측에서 측으로 여부를 앞으로 귀하의 귀하는 귀하가 귀하께 성함이 성함을 성함과 생년월 주소는 주소가 주소로".split())
_NOT_A_NAME_END = re.compile(
    r"(?:팀|처|과장|부장|차장|실장|센터|님|까지|부터|에서|에게|으로|하여|하고|하는|하며|했던|한다|된다|이다|니다|세요|시오|습니|및|등|들|"
    r"[을를는]|번호|주소|일자|일시|기간|내용|사항|정보|서류|계좌|차량|상태|결과|이력|내역|접수|신청|요청|확인|안내|발급|제출|변경|등록|동의|상담|문의|중|된|"
    r"진료|치료|검사|수술|처방|입원|퇴원|보험|청구|지급|결제|환불|이체|입금|해지|갱신|부서|본인|미상|없음|상기|전원|대표|이사)$")
# Second syllables of given names; "진료비", "서비스" and "계약금" fall outside.
_GIVEN_1 = frozenset("가강건겸경고관광교국군권귀규균근금기길나난남내노누늘다단달담대덕도동두라란람래려련령로루리린마만말명모묘무문미민바반배백범별병보복봉비빈사산삼상새샘서석선설섭성세소솔송수숙순슬승시신아안애양어언여연열영예오옥온완용우욱운웅원월유윤율은을음의이익인일임자장재정제조종주준중지진찬창채천철청초춘충치태택판평필하학한해향헌혁현형혜호홍화환훈휘희효흥")
_GIVEN_2 = frozenset("가건걸결겸경곤관광구국권규균근금기길나남늘니다단달담대덕돈동두라란람랑래량련렬령로록룡루리린림만명모무문미민바배백범벽별병보복봉빈상샘생서석선설섭성세솔송수숙순슬승식신아안애양언연열엽영예오옥온완용우욱운웅원유윤율은을음이익인일임자재정제조종주준중지직진찬창채천철청춘출칠태택평표필하학한향헌혁현협형혜호홍화환훈휘흠희")
# Surnames too rare for the general list, but seldom the start of a noun.
_RARE_SURNAMES = frozenset("나엽뇌춘궁음두뢰곡묵묘빙즙견근필랑쾌좌팽려렴림량범섭난돈탄총관빈감경피갈봉복승")
# Common given names that end like a noun does ("신청서", "담당자").
_GIVEN_NAMES = frozenset(
    "은서 윤서 민서 현서 준서 예서 연서 채서 하서 지서 은지 민지 윤지 수지 현지 연지 예지 은주 민주 연주 현주 은성 민성 현성 준성 "
    "은정 민정 윤정 수정 현정 은기 민기 현기 준기 은수 민수 현수 준수 은호 민호 윤호 준호 은미 현미 윤미 민재 현재 윤재 은재".split())
_NOUN_END = frozenset("서자인금일수실장표정지사용상식리호기무문제주성비대원의")


# Listed one by one: a rule for "noun + 나" or "noun + 할" also refuses 이미나 and 이승한.
_LOOKS_LIKE_A_NAME = frozenset("소비자 준수할 통지나 배제나 상해나 공유나 전지나".split())


def _is_name(name: str, cue: int, *, after_role: bool = False) -> bool:
    from redactor.detection.korean_given import _NATIVE_WORDS, is_rare_or_native, is_verb_form

    if is_rare_or_native(name) or cue == _SURE and name in _NATIVE_WORDS:
        return True
    if name in _NOT_NAMES or _NOT_A_NAME_END.search(name) or is_verb_form(name, sure=cue == _SURE):
        return False
    if cue == _SURE:
        return True
    # Before a title or a bare particle ("원고 임상엽은") a noun fits as well, so the
    # name must look like one.
    from redactor.detection.korean import (
        _KOREAN_PERSON_COMMON_WORDS, _KOREAN_SURNAMES, _is_plausible_korean_person_surface)

    if after_role and len(name) > 2 and unfamiliar(name) and not re.fullmatch(_ROLE, name) and name[:2] not in _NOT_NAMES and name[-1] != "실":
        return True
    if not (_is_plausible_korean_person_surface(name) and name not in _KOREAN_PERSON_COMMON_WORDS):
        return False
    if name[:2] in _COMPOUND_SURNAMES:
        return True
    if name in _LOOKS_LIKE_A_NAME:
        return False
    return (name[0] in _KOREAN_SURNAMES | _RARE_SURNAMES and name[1] in _GIVEN_1 and name[2] in _GIVEN_2
            and (cue == _LIKELY or name[2] not in _NOUN_END or name[1:] in _GIVEN_NAMES))


# How much the cue alone proves that it is a person.
_PEOPLE: list[tuple[re.Pattern[str], int]] = [
    (re.compile(rf"(?<![가-힣]){_NAME}\d?{_GAP}?(?:{_TITLE}{_GAP}?)?님(?=[^가-힣]|{_PARTICLE}(?![가-힣])|이시|이라|이세|이신|입니|{_TITLE}|$)"), _SURE),
    (re.compile(rf"(?<![가-힣]){_NAME}{_GAP}?{_TITLE}분(?=[^가-힣]|{_PARTICLE}(?![가-힣])|들|이십|입니|이신|$)"), _SURE),
    (re.compile(rf"(?<![가-힣]){_NAME}{_GAP}?(?:귀하|귀중)(?=[ \t]*(?:\n|$))"), _SURE),
    (re.compile(rf"(?<![가-힣]){_NAME}{_GAP}(?:드림|올림|배상)(?![가-힣])"), _SURE),
    (re.compile(rf"(?<![가-힣]){_NAME}{_GAP}씨(?=[^가-힣]|{_PARTICLE}(?![가-힣])|$)"), _SURE),
    (re.compile(rf"(?<![가-힣])(?:{_LABEL}){_GAP}*[:：]{_GAP}*{_NAME}\d?{_PARTICLE}?(?=[ \t]*(?:[\n(,/|<\[·]|$)|[ \t]+{_TITLE}|님)", re.M), _SURE),
    (re.compile(rf"(?<![가-힣]){_NAME}입니다(?=[.!,\s]|$)"), _BARE),
    (re.compile(rf"(?<![가-힣]){_NAME}(?:은|는|이|가){_GAP}+[^\n.]{{1,30}}[을를]{_GAP}?(?:대표|대리)(?=한다|하며|하고|하여|합니다|했다)"), _BARE),
    # Two-syllable surnames are no other word: "남궁 과장에게".
    (re.compile(rf"(?<![가-힣])(남궁|황보|제갈|독고)(?={_GAP}{_TITLE}(?:님|{_PARTICLE})?(?![가-힣]))"), _SPREAD),
    (re.compile(rf"(?<![가-힣])((?:남궁|황보|제갈|독고)(?!다이)[가-힣]{{1,2}})(?={NAME_ENDING}?(?![가-힣]))"), _SPREAD),
    # Its romanization follows; a scan can lose the closing bracket.
    (re.compile(rf"(?<![가-힣]){_NAME}{_GAP}?\([A-Z][a-z]+(?:-[A-Za-z][a-z]+)?{_GAP}[A-Z][a-z]+(?:-[A-Za-z][a-z]+)?(?=[)\s])"), _BARE),
    # A form spreads the letters: "접수자 : 이 은 서"
    (re.compile(rf"(?<![가-힣])(?:{_LABEL}|접수자|작성자|신청인){_GAP}*[:：]{_GAP}*([{_SPREAD_SURNAMES}] [가-힣] [가-힣])(?=[ \t]{{2,}}|[ \t]*(?:\n|$|[(,/]))"), _SPREAD),
    # Only a person has a phone number, an ID card or a birthday of their own.
    (re.compile(rf"(?<![가-힣]){_ROLE}인?{_GAP}+{_NAME}의{_GAP}+(?=(?:[가-힣]{{2,4}}{_GAP}+)?(?:연락처|전화번호|휴대폰|휴대전화|이메일|신분증|주민(?:등록)?번호|주민번호|"
                rf"운전면허|여권|생년월일|자택|서명|진술|증언|계좌|자녀|배우자|가족|보호자))"), _SURE),
    # "안녕하세요 선생님, 신겨울입니다.", "신겨울 지원자의"
    (re.compile(rf"안녕하(?:세요|십니까|신가요)[^\n]{{0,16}}?[ \t,.!]{_NAME}(?=입니다|이라고{_GAP}합니다|예요|이에요)"), _LIKELY),
    (re.compile(rf"(?<![가-힣]){_NAME}(?={_GAP}+(?:지원자|응시자|참가자|후보자|어린이|아이|아동|군|양)(?:{_PARTICLE}|입니다|{_STOP}))"), _LIKELY),
    (re.compile(rf"(?<![가-힣])본인은{_GAP}+{_NAME}(?=이며|이고|입니다|으로서|로서)"), _SURE),
    (re.compile(rf"(?:성함|이름|성명|명의자|예금주){_GAP}?(?:은|는|이|가){_GAP}+{_NAME}(?=이고|이며|이라|이시|이신|입니다|으로|인데|님|[ \t]*[,(]|이에요|예요|이야|이구요)"), _SURE),
    (re.compile(rf"(?<![가-힣]){_ROLE}인?{_GAP}+(?!{_ROLE}{_GAP}){_NAME}(?=\d?(?:님|께서|께|에게|입니다|이며|이고|은\(는\)|이\(가\)|{_GAP}*\((?:주민|생년|연락|학번|사번|전화|이하|이메일|남|여|만)))"), _SURE),
    (re.compile(rf"(?<![가-힣]){_ROLE}인?{_GAP}+(?!{_ROLE}{_GAP}){_NAME}(?={_PARTICLE}?{_STOP})"), _BARE),
    (re.compile(rf"(?<![가-힣]){_NAME}(?={_GAP}+{_TITLE}(?:님|에게|께서|이|가|은|는|을|를|의|과|와|입니다|{_STOP}))"), _LIKELY),
    (re.compile(rf"(?:팀|부|과|처|실|센터|지점){_GAP}+{_NAME}(?=입니다|이라고{_GAP}|님)"), _SURE),
]
_AFTER_ROLE = {pattern for pattern, _ in _PEOPLE if pattern.pattern.startswith(rf"(?<![가-힣]){_ROLE}")}
# A chat: two or more turns, each opening with a short name and a colon.
_TURN = re.compile(rf"^[ \t]*(?:\[[^\]\n]{{1,20}}\][ \t]*)?({_NAME[1:-1]}|[가-힣]{{2}})\d?[ \t]*[:：][ \t]*(?=\S)", re.M)

_REGION = r"(?:서울|부산|대구|인천|광주|대전|울산|세종|경기|강원|충북|충남|전북|전남|경북|경남|제주)"
_PLATE = r"\d{2,3}[ \t]?[가나다라마거너더러머버서어저고노도로모보소오조구누두루무부수우주아바사자하허호배][ \t]?\d{4}(?!\d|년)"
_NUMBERS: list[tuple[re.Pattern[str], Category]] = [
    (re.compile(rf"(?<![가-힣\d])({_REGION}[ \t]?{_PLATE})"), Category.ID),
    (re.compile(rf"(?:차량|자동차|차번호|번호판|승용차|화물차|트럭|택시)[^\n]{{0,16}}?(?<![\d제])({_PLATE})"), Category.ID),
    (re.compile(rf"(?<![\d제-])({_PLATE})(?=[ \t]?(?:차량|승용차|자동차|번호판|트럭|택시))"), Category.ID),
    (re.compile(r"여권[^\n]{0,24}?(?<![A-Za-z0-9])([A-Z]{1,2}\d{7,8})(?!\d)"), Category.GOV_ID),
    (re.compile(r"(?:신분증|본인[ \t]?확인|신분[ \t]?확인)[^\n]{0,20}?(?<![A-Za-z0-9])([A-Z]{1,2}\d{7,8})(?!\d)"), Category.GOV_ID),
    (re.compile(r"면허[^\n\d]{0,14}((?:1[1-9]|2[0-8])-\d{1,2}-\d{5,6}-\d{2})(?![\d-])"), Category.GOV_ID),
    (re.compile(r"(?:건강[ \t]?보험|보험증|보험[ \t]?번호|가입자|공단)[^\n]{0,30}?(?<![\d-])(\d{11}|\d{1,2}-\d{9,10})(?![\d-])"), Category.GOV_ID),
    (re.compile(r"(?<![\d-])(\d{11})(?![\d-])(?=[^\n]{0,24}(?:건강[ \t]?보험|보험증|가입자|공단))"), Category.GOV_ID),
    (re.compile(r"(?<![\d-])([3-6]\d{3}(?:([ -])\d{4})(?:\2\d{4}){2})(?![\d-])"), Category.CREDIT_CARD),
    (re.compile(r"(?:생년월일|생일|출생)[^\n\d]{0,14}(\d{1,2}년[ \t]?\d{1,2}월[ \t]?\d{1,2}일)"), Category.DATE),
    (re.compile(r"(?<!\d)(\d{1,2}년[ \t]?\d{1,2}월[ \t]?\d{1,2}일)(?=[ \t]?(?:생년월일|생(?![가-힣])|출생))"), Category.DATE),
    (re.compile(r"(?:아이디|ID|계정|사용자명?|회원|닉네임)[^\n가-힣]{0,4}(?:은|는|이|가|명|인)?[ \t:：(]*(?<![A-Za-z0-9@./_-])((?=[A-Za-z_.]*\d|[A-Za-z]+_)[A-Za-z][A-Za-z0-9_.]{4,24})(?![A-Za-z0-9@./-])"), Category.ID),
    (re.compile(r"(?:로그인[ \t]?정보|사용자[ \t]?식별자|접속[ \t]?계정|유저[ \t]?네임)[ \t]*[:：][ \t]*([A-Za-z](?=[A-Za-z_.]*[\d_])[A-Za-z0-9_.]{4,24})(?![A-Za-z0-9@-])"), Category.ID),
    (re.compile(r"(?<![A-Za-z0-9@./_-])((?=[A-Za-z_.]*\d)[a-z][A-Za-z0-9_.]{4,24})(?=(?:으?로[ \t]?(?:로그인|접속|가입)|[이가][ \t]계정))"), Category.ID),
    (re.compile(r"보험[^\n\d]{0,10}번호[ \t:：은는]*(?<![\d-])(\d{10,11})(?![\d-])"), Category.GOV_ID),
    (re.compile(r"(?<![A-Za-z0-9@./_-])((?=[A-Za-z_.]*\d|[A-Za-z]+_)[a-z][A-Za-z0-9_.]{4,24})(?=님|[ \t]?(?:계정|아이디|\((?:아이디|ID)\)))"), Category.ID),
    # An account in brackets after a name: "정윤수 (gom_3776)"
    (re.compile(r"(?<=[가-힣一-龯ぁ-んァ-ヶA-Za-zА-Яа-я])[ ]?[(（]@?([a-z]{2,12}[._][a-z]{0,8}\d{2,6})[)）]"), Category.ID),
]
_LISTED = re.compile(
    rf"(?<![가-힣])[가-힣]{{3}}(?:(?:[과와]|[ \t]?[,·]|[ \t]및)[ \t]?(?:그리고[ \t])?[가-힣]{{3}}(?={_PARTICLE}?{_STOP}|[과와][ \t]))+")
_DATED = re.compile(r"(?<![\d-])(\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])-[1-8]\d{6})(?![\d-])")


def _spans(text: str, start: int, end: int, category: Category, confidence: float) -> TextSpan:
    return TextSpan(start=start, end=end, text=text[start:end], category=category,
                    confidence=confidence, sources=[Source.STRUCTURE])


def addressed(text: str) -> list[TextSpan]:
    from redactor.detection.korean import _KOREAN_PERSON_COMMON_WORDS
    from redactor.detection.korean_given import common_names, familiar_names

    out: list[TextSpan] = []
    names: set[str] = set()

    def person(start: int, end: int) -> None:
        names.add(text[start:end])
        out.append(_spans(text, start, end, Category.PERSON, 0.9))

    for pattern, cue in _PEOPLE:
        for m in pattern.finditer(text):
            if cue == _SPREAD:
                out.append(_spans(text, *m.span(1), Category.PERSON, 0.9))
            elif m.group(1) not in _KOREAN_PERSON_COMMON_WORDS and _is_name(m.group(1), cue, after_role=pattern in _AFTER_ROLE):
                person(*m.span(1))
    # "glued" keeps "지훈아": the ending is not one the engine expects after a name.
    out += [_spans(text, start, end, Category.PERSON, 0.7).model_copy(update={"subtype": "glued"})
            for start, end in familiar_names(text)]
    for start, end in common_names(text):
        person(start, end)
    # "방상철과 전종필이", "곽서준, 방상철, 전종필은": names stand in lists together.
    for m in _LISTED.finditer(text):
        found = [(m.start() + n.start(), n.group()) for n in re.finditer(r"[가-힣]{3,4}", m.group())]
        found = [(at, name if len(name) == 3 else name[:3]) for at, name in found if len(name) == 3 or name[3] in "과와"]
        shaped = [_is_name(name, _BARE) for _, name in found]
        if len(found) > 1 and all(shaped):
            for at, name in found:
                person(at, at + 3)
    said = Counter(m.group(1) for m in _TURN.finditer(text))
    speaks_again = {n for n, times in said.items() if times > 1 and len(said) > 1 and not is_word(n) and n not in _NOT_NAMES}
    turns = [m for m in _TURN.finditer(text) if m.group(1) in speaks_again or _is_name(m.group(1), _SURE)]
    counts = Counter(m.group(1) for m in turns)
    # One "배송지: …" is a form field. A chat has several speakers, and some speak twice.
    if len(counts) > 1 and (len(turns) > len(counts) or len(names & counts.keys()) > 1):
        for m in turns:
            if m.group(1) in names or len(m.group(1)) == 3 and m.group(1)[2] not in _NOUN_END or m.group(1) in speaks_again or unfamiliar(m.group(1)):
                person(*m.span(1))
    for name in sorted(names):
        for m in re.finditer(rf"(?<![가-힣]){name}(?={_PARTICLE}?(?:[^가-힣]|$)|님|입니다|이고|이며)", text):
            if not re.match(r"[ \t]*[:：]", text[m.end():m.end() + 3]):
                out.append(_spans(text, *m.span(), Category.PERSON, 0.85))
    for pattern, category in _NUMBERS:
        out += [_spans(text, *m.span(1), category, 0.9) for m in pattern.finditer(text)]
    # Six digits that are a date, a dash and seven more are a resident number and
    # nothing else, also when the last digit does not add up.
    out += [_spans(text, *m.span(1), Category.GOV_ID, 0.9) for m in _DATED.finditer(text)]
    return out
