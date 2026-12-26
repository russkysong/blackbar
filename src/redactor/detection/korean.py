"""Conservative deterministic detectors for Korean legal documents."""

from __future__ import annotations

import re

from redactor.models import Category, Source, TextSpan
from redactor.detection import checksums
from redactor.detection.korean_given import is_rare_or_native
from redactor.detection.korean_names import _COMPOUND_SURNAMES, NAME_ENDING


_HANGUL_RE = re.compile(r"[가-힣]")
_ATTACHED_PARTICLES = (
    "에게서", "으로", "에게", "에서", "은", "는", "이", "가", "을", "를", "의", "과", "와", "로", "에",
)
# "입니다" ends the word too: "대표이사 최현우입니다."
_WORD_FINAL_PARTICLES = ("께서", "부터", "까지", "도", "만", "입니다")
_VERB_OR_PROSE_RE = re.compile(
    r"(?:수행(?:했|한다|하는)|종료(?:된|된다)|근무한다|"
    r"했(?:다|으며)|한다|된다|있다|없다|이었다|였다|졸업생|전직)"
)
_KOREAN_SURNAMES = frozenset(
    "김이박최정강조윤장임한오서신권황안송전홍유고문양손배백허남심노하곽성차주우구민진지엄채원천방공현함변염여추도소석선설마길연위표명기반왕금옥육인맹제모탁국어은편용류옹빈"
)
# Nouns that name the document, not a party ("계약과 당사자 간에").
# Words that end a region's name ("유럽 경제 지역", "자유무역 구역").
_KOREAN_REGION_TAILS = frozenset({"지역", "구역", "지대", "권역"})
_KOREAN_DOCUMENT_NOUNS = frozenset({"계약", "본계약", "계약서", "기본계약", "협약", "약정", "합의", "합의서", "규정", "조건"})
_KOREAN_ORG_PREFIXES = (
    "주식회사", "유한회사", "합자회사", "합명회사", "법무법인", "법률사무소",
    "사단법인", "재단법인",
)
_KOREAN_ORG_SUFFIXES = (
    "대법원", "법원", "법무부", "정부", "부", "청", "원", "연구원", "센터",
    "대학교", "대학원", "대학", "학교", "협회", "재단", "법인", "회사", "은행", "병원", "당",
)
_KOREAN_GENERIC_ORGS = frozenset(
    {
        "정부", "법원", "법무부", "대학교", "대학", "학교", "센터", "회사", "은행", "병원",
        "판매회사", "일반사무관리회사", "제조사", "발주사", "고객사", "수급사",
    }
)
_KOREAN_PERSON_COMMON_WORDS = frozenset(
    {
        "연락", "노무자", "필요", "신고지점", "지시로", "그리고", "행정실", "민원실", "상담실", "관리실", "교무실", "원무과",
        "소송대리인", "우리", "저희", "환자분", "차주인", "기록자", "바이탈", "확인요", "확인용", "이거도", "그거도", "저거도", "송금을", "도라지", "유치원생", "초등학생", "중학생", "고등학생", "대학생", "대학원생", "유학생", "수험생", "재학생", "졸업생", "휴학생",
        "주소지", "소재지", "거주지", "근무지",
        "이태리", "우주선", "유람선", "이재민", "기준율", "확인됨", "확인함", "이체용", "시설은", "시설이", "시설을", "시설", "전화 부탁", "전화부탁", "연락 부탁", "확인 부탁", "상해나", "배제나", "주도로", "지정된", "주요한", "고요한",
        "최종본", "원가율", "수정본", "등록본", "공개본", "이용률", "이용료", "주문서", "임차료", "유지비",
        # Form fields and everyday nouns of letters, tickets and call centre notes.
        "우선순위", "진단명", "고객명", "은행명", "제출기한", "기안일", "인계자", "인수자", "문의자", "문의처", "공탁자",
        "피공탁자", "지도교사", "위임장", "소환장", "주무관", "사무관", "시스템", "기지국", "최우선", "진료실", "리스트",
        "송금", "통장", "송장", "상담", "송부해", "절차", "명의가", "라우팅테이블", "하향조정", "상향조정", "티켓",
        "임산부", "문화적", "임원진", "경영진", "이사진", "연구진", "주주", "주민", "전원", "정원",
        "우선주", "조정안", "연수원", "유지율", "정지선",
        "이사회", "위원회", "상호간", "쌍방간", "주주총회", "감사위원회", "임신", "성장하여", "이력서", "성별", "이민", "임심중", "강의",
        "정부", "가족", "부부", "자녀", "아내", "남편", "아들", "딸", "현재", "후보자",
        "수상후보자", "추천서", "공적조서", "서식", "서류", "성명", "부서", "서명", "시행령", "생년월일", "직위", "소속",
        "주소", "전화번호", "교수", "교수님", "여사", "사모님", "대표", "이사장", "센터",
        "이후", "또한", "학생", "학생들", "많은", "청년", "청년들", "년간", "감당한", "특히",
        "미국", "한국", "동반", "자연분만", "양육", "대한", "가정", "홈스쿨링", "국제법률대학원",
        "에게", "에게서", "입니다", "합의", "계획서", "다중", "보안", "반납자", "진료", "정보",
        "여권번호", "운전면허", "금액", "신탁금", "신탁업자", "금전",
        "사이", "간의", "의무",
        # Disclosure-table column headers (DART filings): "성명 | 주식수 | 지분율".
        "주식수", "지분율", "비율", "국적", "구분", "합계", "비고", "관계", "직책", "주식",
        "보통주", "보통주식", "종류주식", "변동일", "취득일", "처분일", "수량", "단가", "채무자",
        "채권자", "담보권자", "담보제공자", "최대주주", "특수관계인", "본인", "등기임원",
        "참석여부", "송달받", "기준주", "지분", "인을", "조합", "종류",
        "정정전", "정정후", "정정항목", "정정사유", "정정사항",
        "당사", "합병", "설치", "소멸회사", "존속회사", "피합병회사", "합병회사", "당사회사", "대상회사",
        # Merger/audit vocabulary that rules read as names or parties:
        # "필요한 경우 위원장이", "지배주주와 일반주주 사이에", OCR'd "보고서".
        "경우", "일반주주", "지배주주", "소수주주", "대주주", "기존주주", "주주들",
        "보고서", "에서", "의사", "채권", "위원장", "위원회의",
        "개요", "당기", "전기", "전전기", "당기말", "전기말",
        "계좌", "이고", "이며", "변경", "매출", "변경전", "변경후", "매출액", "이해관계", "이해관계인", "정한",
    }
)
_KOREAN_NAME_TOKEN = r"[가-힣]{2,6}"
_KOREAN_NAME = rf"{_KOREAN_NAME_TOKEN}(?:[ \t]+{_KOREAN_NAME_TOKEN}){{0,2}}"

# Generic references need actual naming evidence, not just a preceding role cue.
_KOREAN_PERSON_REFERENCES = frozenset({
    "또는", "기타", "모두", "자체", "주체", "조력자", "조항", "한글본", "영문본",
    "임원", "종업원", "고객", "프로필", "개요", "명단", "관련된", "으로부터",
    "인사청문회", "인사청문", "특별위원회",
})


def is_generic_korean_person_reference(text: str, start: int, end: int) -> bool:
    # Join the split hearing noun only with its following prose grammar.
    surface = re.sub(r"인사청[ \t]+문(?=과[ \t]+관련된(?:[ \t]|$))", "인사청문", text[start:end])
    words = surface.split()
    if not words or not all(_trim_trailing_particles(word).removesuffix("들") in _KOREAN_PERSON_REFERENCES
                            for word in words):
        return False
    before = text[max(0, start - 40):start].rsplit("\f", 1)[-1]
    after = text[end:end + 80].split("\f", 1)[0]
    if re.search(r"(?<![가-힣])(?:성\s*명|이\s*름|성함)[ \t\r\n]*[:：]?[ \t\r\n]*$", before):
        return False
    from redactor.detection.patterns import _NAME_CUES

    if re.search(r"(?<![A-Za-z])(?:" + '|'.join(re.escape(cue) for cue in _NAME_CUES)
                 + r")[ \t\r\n]*[:：.]?[ \t\r\n]*$", before, re.IGNORECASE):
        return False
    if (re.search(r"(?:^|\n)[ \t]*\d{1,3}[ \t]*\r?\n[ \t]*$", before)
            and has_korean_person_context(text, start, end)):
        return False
    if re.match(r"[ \t\r\n]*(?:교수님|교수|여사|사모님|변호사|판사|목사|박사|씨|회장|이사장|대표이사|대표|이사)\b", after):
        return False
    if re.match(r"[ \t\r\n]*[（(][ \t\r\n]*[㐀-䶿一-鿿]{2,4}[ \t\r\n]*[）)]", after):
        return False
    latin = r"[A-Za-z][A-Za-z'’.\- \t\r\n]{0,80}?"
    romanization = (re.match(rf"[ \t\r\n]*[（(][ \t\r\n]*({latin})[ \t\r\n]*[）)]", after)
                    or re.search(rf"({latin})[ \t\r\n]*[（(][ \t\r\n]*$", before))
    if romanization:
        pair = (''.join(words), ''.join(romanization.group(1).split()).casefold().replace('’', "'"))
        if pair not in _BILINGUAL_LEGAL_PAIRS:
            return False
    return True


# "김지원", "이서원": given names that end like an institute ("연구원", "병원").
_GIVEN_NAME_IN_WON_RE = re.compile(
    r"(?:지|채|태|서|정|혜|주|도|가|소|예|시|규|성|승|재|종|희|효|현|하|해|세|영|유|은|경|동|상|창|찬|준|다|보|명|용|기|민|수|석|인|장|호|홍|화|형)원")
# Food, plants and places that open with a surname. No name ends in 밥, 떡, 죽 or 탕.
_FOOD_AND_PLANTS = re.compile(r"(?:김치|[가-힣]{1,3}(?:밥|떡|죽|탕|찌개|김치|만두|국수|버섯|나물|고추|나무|꽃잎)|강낭콩|오미자|구기자|노가리|황태국|배추국|한정식|김치전|김밥집|국수집|표고|송이|은행잎|옥수수|우거지|"
                              r"백일홍|연산홍|봉선화|도라지|고구마|오징어|고등어|주꾸미|양배추|마늘종|양상추|민들레|고추장|양념장|육개장|성게알|소고기|노른자|유산균|인절미|백설기|유자차|국화차|한라봉|천혜향|방어회|연어회|전어회|"
                              r"차돌박|구절판|신선로|탕평채|유채꽃|진달래|개나리|미나리|민어회|복숭아|강황|석류|우엉차|방울토|선인장|안개꽃|은방울|양귀비|국화꽃|신발장|현미유|포도주|막걸리|피조개|조개젓|한우육|주전자|도시락|전기솥)(?:[을를는의도만와과]|에는?|으?로)?")
_NOUNS_IN_WON = frozenset(
    "구성원 주성원 조직원 전지원 조정원 신청원 고지원 연수원 연구원 공공원 유치원 임직원 국세원 최상원 전상원 심사원 조사원 강사원 "
    "전도원 전기원 전화원 제도원 정비원 국민원 추가원 공급원 진정원 기재원 고용원 우정원 공유원 방지원 양성원 채용원 표기원 표시원".split())


def _is_name_in_won(name: str) -> bool:
    return bool(name[:1] in _KOREAN_SURNAMES and len(name) == 3
                and _GIVEN_NAME_IN_WON_RE.fullmatch(name[1:]) and name not in _NOUNS_IN_WON)


def _is_plausible_korean_person_surface(surface: str) -> bool:
    value = " ".join(surface.split())
    tokens = value.split()
    return bool(
        1 <= len(tokens) <= 3
        and re.fullmatch(_KOREAN_NAME, value)
        and not any(token in _KOREAN_PERSON_COMMON_WORDS for token in tokens)
        and (not value.endswith(_KOREAN_ORG_SUFFIXES) or _is_name_in_won(value))
        and not _VERB_OR_PROSE_RE.search(value)
    )


def _person_noise_token(token: str) -> bool:
    value = token.strip()
    root = value
    for particle in (*_ATTACHED_PARTICLES, "인"):
        if root.endswith(particle) and len(root) - len(particle) >= 2:
            root = root[: -len(particle)]
            break
    return bool(
        value in _KOREAN_PERSON_COMMON_WORDS
        or root in _KOREAN_PERSON_COMMON_WORDS
        or value.endswith(("들이", "까지", "에서", "으로", "에게", "하여", "하고", "하며", "했던", "하는"))
        or (value.endswith("한") and len(value) >= 3)
    )


def _titled_candidate_is_company(surface: str) -> bool:
    """"주식회사 한빛 대표이사 …", "한빛상사 대표 …": the firm, not the title holder."""
    if re.search(r"주식회사|유한회사|합자회사|합명회사|법무법인|\(주\)|㈜", surface):
        return True
    words = surface.split()
    return bool(words) and bool(re.search(
        r"[가-힣]{2,}(?:상사|물산|산업|건설|전자|화학|제약|통상|무역|증권|보험|그룹|홀딩스)$",
        _trim_trailing_particles(words[-1]),
    ))


def _relabel_finditer(pattern: re.Pattern[str], text: str):
    """finditer that resumes at each captured value, not after it.

    "대리인 변호사 이현우": the first match takes "변호사" as the value of
    "대리인". Resuming there lets "변호사" act as the label for "이현우".
    """
    pos = 0
    while (match := pattern.search(text, pos)) is not None:
        yield match
        pos = max(match.start(1), match.start() + 1)


_SELF_REFERENCES = frozenset({
    "본인", "귀하", "상기인", "당사", "저희", "위임인", "신청인",
    # "양 당사회사의 대표이사": the parties to a merger, not a name.
    "당사회사", "상대회사", "대상회사", "합병법인", "피합병법인",
})


def _trim_titled_person_candidate(
    text: str, start: int, end: int
) -> tuple[int, int] | None:
    tokens = list(re.finditer(_KOREAN_NAME_TOKEN, text[start:end]))
    while tokens and _person_noise_token(tokens[-1].group(0)):
        tokens.pop()
    if not tokens:
        return None
    chosen = tokens[-2:]
    if len(chosen) == 2 and _person_noise_token(chosen[0].group(0)):
        chosen = chosen[-1:]
    # "유고 시에는 성상현 위원이": a full name right before the title is the
    # holder; the clause before it is not part of the name.
    if len(chosen) == 2 and _korean_full_name_shape(chosen[-1].group(0)):
        chosen = chosen[-1:]
    new_start = start + chosen[0].start()
    new_end = start + chosen[-1].end()
    # "회사는 변호사를 …": a topic/object-marked noun before a title is the
    # clause's subject, not the titled person's name.
    if re.search(r"(?:는|를)$", text[new_start:new_end]) and len(''.join(text[new_start:new_end].split())) <= 3:
        return None
    # "본인은 대표이사 …": a self or party reference before the title is the
    # speaker, not a name ("김지은" also ends in 은, so match the word itself).
    if _trim_trailing_particles(''.join(text[new_start:new_end].split())) in _SELF_REFERENCES:
        return None
    if _titled_candidate_is_company(text[new_start:new_end]):
        return None
    # "대리인 변호사 이현우": a role label before the title is not a name.
    if _PERSON_LABEL_WORD_RE.fullmatch(_trim_trailing_particles(''.join(text[new_start:new_end].split()))):
        return None
    # A legal entity's representative is not a person named by its possessive noun.
    if (text[new_start:new_end].endswith('의')
            and ''.join(text[new_start:new_end - 1].split())
            in {hangul for hangul, _ in _BILINGUAL_LEGAL_PAIRS}):
        return None
    if not _is_plausible_korean_person_surface(text[new_start:new_end]):
        return None
    # "반드시 합리적인 변호사 수수료", "각 당사자의 대표", "자신의 선택에
    # 따라 변호사", "보상받는 당사자가 변호사와", "별도의 변호사": a modifier,
    # role or document word, a locative, or a verb form before the title is
    # clause prose, not the titled person's name.
    for w in text[new_start:new_end].split():
        stem = _trim_trailing_particles(w)
        if (w.endswith(("적인", "적으로", "에", "받는", "하는", "되는"))
                or w in _KOREAN_MODIFIER_WORDS or stem in _KOREAN_MODIFIER_WORDS
                or stem in _KOREAN_ROLE_ALIASES or stem in _KOREAN_DOCUMENT_NOUNS):
            return None
    # OCR splits the surname off: "백 창현 위원장". A lone surname syllable
    # right before a two-syllable name belongs to it (checked after the
    # plausibility tests above, which expect whole words).
    if new_end - new_start == 2:
        lone = re.search(r"(?<![가-힣])([가-힣])[ \t]$", text[max(0, new_start - 3):new_start])
        if lone and lone.group(1) in _KOREAN_SURNAMES:
            new_start -= 2
    return new_start, new_end


def is_korean_role_word(word: str) -> bool:
    """A Hangul role or label word, with any particle ("대표자", "당사자는")."""
    stem = _trim_trailing_particles(word)
    return bool(re.fullmatch(r"[가-힣]+", stem)) and (
        stem in _KOREAN_ROLE_ALIASES or bool(_PERSON_LABEL_WORD_RE.fullmatch(stem)))


def _colonless_label_name(name: str) -> bool:
    """A label without a colon is weak evidence, so what follows must be a
    full name whose given name uses a name syllable ("증인 인터뷰" is a
    witness interview, "채권자 권리의" a creditor's rights)."""
    if not _korean_full_name_shape(name):
        return False
    given = name[2:] if name[:2] in _COMPOUND_SURNAMES else name[1:]
    return given[0] in _GIVEN_SYLLABLES or given[-1] in _GIVEN_FINAL_SYLLABLES


def _slash_paired_with_role(text: str, end: int) -> bool:
    """True when "/role" follows: "원리인/대리인", "고용주/직원"."""
    partner = re.match(r"[ \t]*/[ \t]*([가-힣]+)", text[end:])
    return bool(partner) and (bool(_PERSON_LABEL_WORD_RE.fullmatch(partner.group(1)))
                              or partner.group(1) in _KOREAN_ROLE_ALIASES)


_KOREAN_MODIFIER_WORDS = frozenset({"반드시", "모든", "기타", "해당", "다른", "일반", "각종", "소정의", "관련",
                                    "따라", "별도", "자신", "각자", "상대방", "선택"})


def has_korean_person_context(text: str, start: int, end: int) -> bool:
    """Return whether nearby Korean syntax identifies a span as a person."""
    before = text[max(0, start - 24) : start].rsplit("\f", 1)[-1]
    after = text[end : min(len(text), end + 16)].split("\f", 1)[0]
    if (re.search(r"(?:^|\n)[ \t]*\d{1,3}[ \t]*\r?\n[ \t]*$", before)
            and re.match(r"[ \t]*(?:\r?\n|$)", after)
            and not any(ch in text[start:end] for ch in "\r\n\f")):
        table = re.split(r"\r?\n[ \t]*\r?\n", text[max(text.rfind("\f", 0, start) + 1, start - 4000):start])[-1]
        if re.search(r"(?:^|\n)[ \t]*(?:성\s*명|의원명|위원명)[ \t]*(?:\r?\n|$)", table):
            return True
    return bool(
        re.search(
            r"(?:수상후보자|후보자|성\s*명|이\s*름|성함|신청인|신청자|민원인|청구인|"
            r"기안자|결재자|검토자|보고자|보호자|대리인|참석자|"
            r"당사자|원고|피고|고소인|수신자|발신자|수신인|"
            r"피의자|피해자|용의자|목격자|참고인|증인|"
            r"신고자|신고인|추천인|환자|"
            r"대표자|담당자|작성자|"
            r"계약자|임차인|임대인|보증인|피보험자|가입자|근로자|사원|"
            r"예금주|수령인|수취인|입금자|송금인|"
            r"아내|남편|딸|아들|배우자|부친|모친|자녀)\s*[:：]?\s*$",
            before,
        )
        or re.match(
            r"\s*(?:교수님|교수|여사|사모님|변호사|회장|대표|이사장|판사|목사|박사|씨)\b",
            after,
        )
    )


def trim_korean_entity(
    text: str,
    start: int,
    end: int,
    category: Category | None = None,
) -> tuple[int, int]:
    """Remove Korean grammar/prose attached to a PERSON/ORG candidate.

    English NER tokenizers commonly absorb a no-space postposition
    (``Helen Carter는``) or an entire Korean continuation.  Korean NER can also
    include the particle on a Hangul name.  Return source-exact boundaries.

    Mixed-script Korean organizations (``LG전자``, ``SK하이닉스``) must keep
    their Hangul body — the Latin-cut applies only to person-like spans.
    """
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    surface = text[start:end]
    if not surface:
        return start, end
    # "Michael 최": a Korean surname after a Western given name, not a particle.
    if category is Category.PERSON and re.fullmatch(r"[A-Z][A-Za-z'’-]+ [김박최정강조윤임한오서신권황안송홍유고문양손배백허남심노곽성차구민]", surface):
        return start, end
    # No particle stands right before a colon: in "순인은: 네" the speaker is 순인은.
    if category is Category.PERSON and re.fullmatch(r"[가-힣]{3}", surface) and re.match(r"[:：]", text[end:end + 1]):
        return start, end
    # "주식회사 하나은행이며", "최현우입니다": a copula ending is not the name.
    copula = re.search(r"(?:이며|이고|입니다|이다)$", surface)
    if copula and len(surface) - len(copula.group(0)) >= 2 and "가" <= surface[copula.start() - 1] <= "힣":
        end -= len(copula.group(0))
        surface = text[start:end]

    # shortcut: ambiguous three-syllable names keep their last syllable; revisit with annotated two-syllable-name cases.
    if (category is not Category.ORG
            and (re.fullmatch(r"[가-힣]{3}", surface)
                 or len(surface) == 4 and surface[:2] in _COMPOUND_SURNAMES)
            and (is_korean_entity_candidate(surface, Category.PERSON) or is_rare_or_native(surface))):
        return start, end

    # Latin entity followed immediately by Korean grammar/prose.
    if category is not Category.ORG and any(
        "A" <= ch <= "Z" or "a" <= ch <= "z" for ch in surface
    ):
        first_hangul = next(
            (i for i, ch in enumerate(surface) if "가" <= ch <= "힣"), None
        )
        if first_hangul is not None:
            end = start + first_hangul
            while end > start and text[end - 1].isspace():
                end -= 1
            return start, end

    if category is Category.ORG:
        for particle in _ATTACHED_PARTICLES:
            match = re.match(rf"^(.+?){particle}\s+(.+)$", surface)
            if match and re.search(
                rf"(?<![가-힣])(?:{_VERB_OR_PROSE_RE.pattern})(?![가-힣])", match.group(2)
            ):
                return start, start + len(match.group(1))

    # A particle followed by whitespace marks the end of the entity.
    for particle in _ATTACHED_PARTICLES:
        match = re.match(rf"^([가-힣]{{2,24}}?){particle}(?=\s)", surface)
        if match:
            return start, start + len(match.group(1))

    # "늘푸른치과", "연세내과": this 과 is a department, not "and".
    if category is Category.ORG and re.search(r"(?:치|안|내|외|피부|소아|소년|부인|인후|비뇨기|정신|의학)과$", surface):
        return start, end
    # Long particles can follow one-syllable given names; short endings are ambiguous.
    for particle in _ATTACHED_PARTICLES:
        if (surface.endswith(particle) and len(surface) - len(particle) >= 2
                and (category is not Category.PERSON
                     or len(surface.split()[-1]) - len(particle) >= (1 if len(particle) > 1 else 2))):
            return start, end - len(particle)
    return start, end


def is_korean_entity_candidate(text: str, category: Category, *, person_context: bool = False) -> bool:
    """Conservative grammatical gate for Korean PERSON/ORG NER candidates."""
    surface = text.strip()
    if not surface or not _HANGUL_RE.search(surface):
        return True
    if surface in _PUBLIC_BODIES:
        return False
    if _VERB_OR_PROSE_RE.search(surface) or re.search(r"[을를은는이가의]\s", surface):
        return False
    if category is Category.PERSON:
        compact = "".join(surface.split())
        if (person_context and re.fullmatch(r"[가-힣]{3,4}", compact)
                and not any(ch in surface for ch in "\r\n\f")):
            surface = compact
        if not _is_plausible_korean_person_surface(surface):
            return False
        tokens = surface.split()
        complete_han_name = (person_context and len(tokens) == 1 and surface.endswith("한")
                             and (len(surface) == 3 or len(surface) == 4 and surface[:2] in _COMPOUND_SURNAMES))
        if any(_person_noise_token(token) for token in tokens) and not complete_han_name:
            return False
        if surface in _KOREAN_GENERIC_ORGS:
            return False
        if surface in _KOREAN_ROLE_ALIASES or _trim_trailing_particles(surface) in _KOREAN_ROLE_ALIASES:
            return False
        if (len(tokens) >= 2 and re.fullmatch(r"[가-힣 \t]+", surface)
                and all(len(token) >= 4 for token in tokens)):
            # Two long Hangul words are a noun phrase the model read as a
            # person ("성과배분 산정방법"); names keep a short part ("알렉산더 모건").
            return False
        # A four-syllable name has a two-syllable surname ("남궁민수"); with a
        # one-syllable "surname" it is a noun ("지체일수", "기성부분").
        if len(tokens) == 1 and len(surface) == 4 and surface[:2] not in _COMPOUND_SURNAMES:
            return False
        return len(tokens) >= 2 or (
            len(surface) <= 4
            and (surface[0] in _KOREAN_SURNAMES or surface[:2] in _COMPOUND_SURNAMES)
        )
    if category is Category.ORG:
        if surface in _KOREAN_GENERIC_ORGS:
            return False
        if not re.fullmatch(r"[가-힣A-Za-z0-9·&().\-\s]{2,40}", surface):
            return False
        if any("A" <= ch <= "Z" or "a" <= ch <= "z" for ch in surface):
            return True
        return surface.startswith(_KOREAN_ORG_PREFIXES) or surface.endswith(
            _KOREAN_ORG_SUFFIXES
        )
    return True


_KOREAN_ROLE_ALIASES = frozenset(
    {
        "갑", "을", "병", "정", "무", "기", "경", "신", "임", "계",
        "법인", "회사", "당사자", "갑사", "을사", "인턴", "수습", "직원",
        "근로자", "사용자", "위탁자", "수탁자", "위임인", "수임인",
        "매도인", "매수인", "임대인", "임차인", "보증인", "채권자", "채무자",
        "공급업자", "대리점", "공급자", "인수인", "양수인", "양도인", "승계인", "고용주", "송달인",
        "갑인", "을인", "원고", "피고", "신청인", "피신청인",
        "유언자", "수증자", "증여자",
        # Case particles / honorifics / form labels mistaken for aliases.
        "에게", "에게서", "께서", "에서", "으로", "로서", "로써",
        "성명", "이름", "성함", "주소", "연락처", "전화", "생년월일",
    }
)
_KOREAN_ORG_NAME_NOISE = frozenset(
    {
        "계약", "본계약", "용역", "공급", "판매", "구매", "서비스", "업무",
        "프로젝트", "본", "상기", "하기", "해당", "관련", "당해", "위", "동",
    }
)


def _trim_trailing_particles(surface: str) -> str:
    """Drop Korean case particles glued to the end of an org/person surface."""
    value = surface
    while True:
        trimmed = False
        # 을 follows a consonant, so in "동노을" and "변가을" it is the name's own.
        if value.endswith("을") and "가" <= value[-2:-1] <= "힣" and (ord(value[-2]) - 0xAC00) % 28 == 0:
            return value
        for particle in _ATTACHED_PARTICLES:
            if value.endswith(particle) and len(value) - len(particle) >= 2:
                value = value[: -len(particle)]
                trimmed = True
                break
        if not trimmed:
            return value


def _is_plausible_suffix_org_name(name: str) -> bool:
    """Reject particle-marked clause words before 주식회사 (e.g. 계약은 주식회사)."""
    value = name.strip()
    if len(value) < 2:
        return False
    if value.endswith(_ATTACHED_PARTICLES):
        return False
    # The end of the previous sentence ("약정한다.") or an English function
    # word ("and", "to") in front of a prefix-form company is not its name.
    if value.endswith(".") or (value.isascii() and value.islower()):
        return False
    trimmed = _trim_trailing_particles(value)
    if (trimmed in _KOREAN_ORG_NAME_NOISE or trimmed in _KOREAN_GENERIC_ORGS
            or value in _KOREAN_ROLE_ALIASES):
        return False
    if trimmed in _KOREAN_PERSON_COMMON_WORDS:
        return False
    return True


# "바쁘시겠지만 주식회사 해든바이오": the verb belongs to the sentence, the firm comes after.
_CLAUSE_BEFORE_COMPANY = re.compile(
    r"(?:지금|방금|아까|오늘|어제|내일|이번|우리|저희|그냥|근데|그리고|그래서|이미|아직|현재|당시|결국|바로|일단|혹시|여기|거기|저기|최근|매년|올해|작년|내년)|[가-힣]+(?:지만|는데|은데|면서|아서|어서|해서|하여|하고|하며|으며|되어|되며|부터|까지|에서|으로|하는|있는|없는|했던|하신|하실|드린|니다|세요|따라|위해|위하여|대해|대하여|통해|의해|의하여|관련)")
_PREFIX_COMPANY_ENDINGS = ("은행", "회사", "공사", "조합", "협회", "재단", "병원", "학교")
# A deleted page break glues the next title on. A short tail such as 연합회 stays.
_GLUED_TITLE_MIN = 4


def _prefix_company_name(hangul: str) -> str:
    """Company after a leading mark, without the next word glued on."""
    trimmed = _trim_trailing_particles(hangul)
    cut_at = None
    for ending in _PREFIX_COMPANY_ENDINGS:
        at = trimmed.find(ending)
        if at < 0:
            continue
        end = at + len(ending)
        if len(trimmed) - end >= _GLUED_TITLE_MIN and (cut_at is None or end < cut_at):
            cut_at = end
    if cut_at is None:
        return trimmed
    return trimmed[:cut_at]


def _won_amount_is_par(text: str, start: int) -> bool:
    """1좌당 1원 and a 기준가격 of 1000원 are the fund's par, not a payment."""
    window = text[max(0, start - 48) : start]
    cut = max(window.rfind(mark) for mark in (".", "\n", "。"))
    if cut >= 0:
        window = window[cut + 1 :]
    return "1좌" in window or "기준가격" in window


def person_span_cuts_hangul_token(text: str, start: int, end: int, surface: str) -> bool:
    """A clause word or a slice of a longer Hangul word is not a person.

    A following case particle ("김민준은") stays. A preceding Hangul character
    means the span started mid-word ("투자신탁금" cut to "신탁금").
    """
    if not surface or not any("가" <= ch <= "힣" for ch in surface):
        return False
    if surface in _KOREAN_PERSON_COMMON_WORDS:
        return True
    if start > 0 and "가" <= text[start - 1] <= "힣":
        return True
    rest = text[end:]
    if rest and "가" <= rest[0] <= "힣":
        if any(rest.startswith(particle) for particle in _ATTACHED_PARTICLES):
            return False
        # "주연혜님", "빈채원입니다": an honorific or "is" ends the name too.
        if len(surface) >= 3 and rest.startswith(("님", "씨", "입니다", "이고", "이며", "이라", "이신", "이시", "인데", "이에요", "예요")):
            return False
        if len(surface) == 2 and surface not in ("아가", "아저", "마음", "말솜") and re.match(r"씨(?:[^가-힣]|한테|에게|가|는|를|랑|도|와|께|의|네|$)", rest):
            return False
        # "준환한테", "수연아": only a person is spoken to like this.
        if len(surface) == 2 and re.match(r"(?:이)?(?:한테|에게|께|랑)|[아야](?:[^가-힣]|$)", rest):
            from redactor.detection.lone_first_names import _names_ko

            if surface in _names_ko():
                return False
        if len(surface) >= 3 and re.fullmatch(r"[가-힣]{3,4}", surface) and re.match(NAME_ENDING, rest):
            return False
        # "어진솔도", "박영수만": these particles count only as the word's end.
        return not any(rest.startswith(p) and not ("가" <= rest[len(p):len(p) + 1] <= "힣")
                       for p in _WORD_FINAL_PARTICLES)
    return False


def _is_distinctive_korean_alias(alias: str) -> bool:
    """True when a (이하 '…') short name is a party alias, not a role word."""
    value = alias.strip()
    if not value or value in _KOREAN_ROLE_ALIASES:
        return False
    if re.fullmatch(r"[가-힣]{2,6}", value):
        return (
            value not in _KOREAN_PERSON_COMMON_WORDS
            and value not in _KOREAN_GENERIC_ORGS
            and value not in _KOREAN_ORG_NAME_NOISE
        )
    if re.fullmatch(r"[A-Z]{2,6}", value):
        return True
    return bool(re.fullmatch(r"[A-Za-z][A-Za-z0-9 .'-]{0,20}", value))


def _iter_korean_surface_hits(text: str, surface: str):
    """Yield (start, end) for Hangul surfaces at token boundaries.

    Allows a trailing particle (한빛은) but rejects embedding inside a longer
    Hangul token (한빛 inside 한빛테크).
    """
    if not surface:
        return
    if any("가" <= ch <= "힣" for ch in surface):
        pattern = re.compile(rf"(?<![가-힣]){re.escape(surface)}")
        for match in pattern.finditer(text):
            after = text[match.end() :]
            if not after or not ("가" <= after[0] <= "힣"):
                yield match.start(), match.end()
                continue
            for particle in _ATTACHED_PARTICLES:
                if after.startswith(particle):
                    rest = after[len(particle) :]
                    if not rest or not ("가" <= rest[0] <= "힣"):
                        yield match.start(), match.end()
                    break
    else:
        for match in re.finditer(re.escape(surface), text):
            yield match.start(), match.end()


_LEGAL_ORG_PREFIX = (
    r"(?:법무법인(?:\s*\(\s*유한\s*\))?|주식회사|유한회사|합자회사|"
    r"합명회사|사단법인|재단법인)"
)
_LEGAL_ORG_RE = re.compile(
    # The name ends on a letter or digit, never on the sentence's own period.
    rf"(({_LEGAL_ORG_PREFIX})\s*([가-힣A-Za-z0-9·&.-]{{1,23}}[가-힣A-Za-z0-9]))"
)
_LEGAL_ORG_SUFFIX_RE = re.compile(
    r"(?<![가-힣A-Za-z0-9])"
    # Same line only: in a table, "0.5⏎주식회사 EKK파트너스" is a number cell
    # followed by a prefix-form company, not "0.5 주식회사".
    # OCR splits names and forms: "히트 2025 홀딩스유한 회사". Only a word
    # before a number and the number itself may lead, so prose words such as
    # "및" ("and") before a company are never pulled in.
    r"(((?:[가-힣]{1,4}[ \t](?=\d))?"
    r"(?:\d{1,6}[ \t](?=[가-힣A-Za-z0-9]{2,}))?"
    r"[A-Za-z0-9·&.-]*[가-힣A-Za-z0-9·&.-]{1,20})[ \t]*"
    r"(?:주식[ \t]?회사|유한[ \t]?회사|합자[ \t]?회사|합명[ \t]?회사|유한책임[ \t]?회사))"
    r"(?=(?:과|와|은|는|이|가|을|를|의|에|로|도|만|,|;|:|\.|\(|（|\)|）|\"|'|\s|$))"
)
# "(주)" / "㈜" are the forms trust agreements use instead of "주식회사".
_LEGAL_ORG_ABBREV_RE = re.compile(
    r"(?<![가-힣A-Za-z0-9])"
    # OCR often puts a space before the mark: "평택엘지로서희제일차 (주)".
    # A space before the mark comes from OCR; then the name must have three or
    # more syllables, so table headers like "변경 (주)" (shares after change)
    # are not companies.
    r"(([가-힣]{2,30})(?:\([ \t]?주[ \t]?\)|(?<=[가-힣]{3})[ \t]\([ \t]?주[ \t]?\)|㈜|\(유\)|\(사\)))"
)
# The mark also sits in front: "㈜한국씨티은행". Folding turns ㈜ into "(주)".
_LEGAL_ORG_MARK_PREFIX_RE = re.compile(
    r"(?<![가-힣A-Za-z0-9])"
    # OCR spaces the mark: "( 주 ) 로엔킴".
    r"((?:㈜|\([ \t]?주[ \t]?\)[ \t]?|\(유\)|\(사\))([가-힣]{2,30}))"
)
_PUBLIC_BODIES = frozenset({"금융투자협회"})
_LATIN_NAME = (
    r"[A-Z][A-Za-z'’.-]*(?:[ \t]+(?:[A-Z]\.|[A-Z][A-Za-z'’.-]*)){0,4}"
)
_BILINGUAL_CAPTION_NOUNS = frozenset({'original', 'copy', 'material', 'document', 'attachment', 'enclosure'})
_BILINGUAL_CAPTION_MODIFIERS = frozenset({'enclosed', 'attached', 'public', 'certified', 'sealed', 'confidential'})
_BILINGUAL_LEGAL_PAIRS = frozenset({
    ('대상회사들', 'companies'), ('면책의무자', 'indemnifyingparty'),
    ('면책대상자', 'indemnifiedparty'), ('정부기관', 'governmentalentity'),
    ('인수권', 'warrant'), ('지분권', 'equityinterests'), ('법령', 'law'),
    ('지식재산', 'intellectualproperty'), ('설립관련서류', 'organizationaldocuments'),
    ('규정', 'stipulation'), ('판정', 'award'), ('명령', 'injunction'), ('면허', 'permit'),
    ('현재상태보고', 'currentreport'), ('회사', "company'sannualreport"),
    ('회사의연말보고서', "company'sannualreport"),
    ('회사분기보고서', "company'squarterlyreport"),
})
_DEFINED_ALIAS_RE = re.compile(
    rf"(?<![가-힣A-Za-z])([가-힣]{{2,6}}|{_LATIN_NAME})"
    rf"\s*\(\s*이하\s*['\"“‘]([^'\"”’]{{1,20}})['\"”’]"
)
# Colon or whitespace after the label — but not a glued particle
# ("당사자에게" has neither, so "에게" cannot be captured as a name).
# Optional trailing case particle is outside the capture group.
# What a role label governs in prose ("대표이사 선임은 …"), not who holds it.
_ROLE_PROSE_NOUNS = frozenset(
    {"선임", "해임", "사임", "취임", "퇴임", "연임", "변경", "교체", "임기", "명의", "직인", "유고"}
)
_PERSON_LABELS = (
    r"(?:성\s*명|이\s*름|성함|신청인|신청자|민원인|청구인|"
    r"기안자|결재자|검토자|보고자|보호자|대리인|참석자|"
    r"당사자|원고|피고|고소인|수신자|발신자|수신인|"
    r"피의자|피해자|용의자|목격자|참고인|증인|"
    r"신고자|신고인|추천인|환자|"
    r"대표자|담당자|"
    r"계약자|임차인|임대인|보증인|피보험자|가입자|근로자|사원|"
    # Contract roles that name a signatory or counterparty.
    # OCR splits the title: "대표 이사 박성민".
    r"입회인|대표\s?이사|사내\s?이사|사외\s?이사|매도인|매수인|양도인|양수인|"
    r"채권자|채무자|위임인|수임인|중재인|서명인|서명자|검수자|인수자|인도자|"
    # Professional titles written before the name ("담당 변호사 정우성").
    r"변호사|변리사|회계사|세무사|노무사|법무사)"
)
# A label followed by another label is a heading ("계약당사자 대리인"), not a name.
_PERSON_LABEL_WORD_RE = re.compile(_PERSON_LABELS)
_LABELED_PERSON_SIMPLE_RE = re.compile(
    _PERSON_LABELS +
    r"(?:\s*[:：][ \t]*(?:\r?\n[ \t]*)?|[ \t]+)([가-힣]{2,4})"
    # Copula endings too: "대표이사 최현우입니다", "…최현우이며".
    r"(?:입니다|이며|이고|에게|께서|은|는|이|가|을|를|의|과|와|도|만)?"
    # "대표이사 백성진(소멸회사 주식 …)": a parenthetical may follow the name.
    r"(?=,|\.|\s|:|\(|$)"
)
# Signature blocks space a name out by syllable ("대표 김 민 준 (인)").
# Only after a person label, with a known surname first.
_SPACED_KOREAN_NAME_RE = re.compile(
    # Audit-report signatures space the label too: "대 표 이 사  최 경 수".
    # Cover pages put the name on the next line, with no-break spaces
    # ("대 표 이 사 :⏎백 성 진").
    r"(?:" + _PERSON_LABELS[3:-1] + r"|대표|대\s+표\s+이\s+사)[ \t\xa0]*[:：]?[ \t\xa0]*(?:(?:\n[ \t\xa0]*){1,3}|[ \t\xa0])"
    r"([" + "".join(sorted(_KOREAN_SURNAMES)) + r"][ \t\xa0][가-힣][ \t\xa0][가-힣])(?![가-힣])"
    # A fourth spaced syllable ("주 주 총 회") makes it a spaced-out word.
    r"(?![ \t\xa0][가-힣](?![가-힣]))"
)
# Space-ok banking payee labels ("예금주 박지훈").
_LABELED_PAYEE_RE = re.compile(
    r"(?:예금주|수령인|수취인|입금자|송금인)\s+([가-힣]{2,4})"
    r"(?:은|는|이|가|을|를|의)?"
    r"(?=,|\.|\s|:|$)"
)
_EN_LABELED_KOREAN_PERSON_RE = re.compile(
    r"\b(?i:contact|counsel|witness|reviewer|representative|notice[ \t]+to|copy[ \t]+to|"
    r"signed[ \t]+by|signatory|attention|attn\.?|Mr\.|Ms\.|Dr\.)"
    r"[ \t]*:?[ \t]+([가-힣]{2,4})(?:에게|은|는|이|가|을|를|의)?(?=[,.;\s]|$)"
)
_NARRATIVE_KOREAN_PERSON_RE = re.compile(
    r"(?<![가-힣])([가-힣]{3,4})(?:에게|은|는|이|가|의)[ \t]+"
    r"(?=전달|교부|서명|검토|입회|확인|증명|작성|보관|인도)"
)
# Syllables common in Korean given names. With a surname in front and both
# given syllables from this set, a token standing alone between delimiters
# (list item, table cell, bracket, end of line) reads as a full name. Particle
# syllables are left out of the last position so "주민은" is not a name.
_GIVEN_SYLLABLES = frozenset(
    "가건경규나다도동라람래리린림미민빈서석선성세솔수승시아안연영예온우욱원유윤율은인"
    "재정주준지진찬채태하한해혁현형혜호환후훈희늘"
)
_GIVEN_FINAL_SYLLABLES = _GIVEN_SYLLABLES - frozenset("가도은인의이서")


def _korean_full_name_shape(name: str) -> bool:
    """Surname plus a two-syllable given name: what a label without a colon
    ("입회인 표서준", not "당사자 일방") must be followed by."""
    given = name[2:] if name[:2] in _COMPOUND_SURNAMES else name[1:]
    return len(given) == 2 and (name[:2] in _COMPOUND_SURNAMES or name[0] in _KOREAN_SURNAMES)
_STANDALONE_KOREAN_NAME_RE = re.compile(
    # HTML table cells extract indented (" 이채민 "), so leading spaces are allowed.
    r"(?:^[ \t]*|(?<=[:：|,;/\[(])|(?<=[:：|,;/][ \t]))"
    r"([가-힣]{3,4})"
    r"(?=[ \t]*(?:\r?$|[,;|\])/]|\.(?:\s|$)))",
    re.MULTILINE,
)
# The same name shape as one Hangul word inside an English sentence
# ("appoints 표서준 as secretary").
_EMBEDDED_KOREAN_NAME_RE = re.compile(
    # After an English word, not a one-letter checkbox mark ("O or V 표시해").
    r"(?:(?<=[A-Za-z]{2}[ \t])|(?<=[A-Za-z]{2}[.,;:][ \t]))([가-힣]{3,4})(?![가-힣])"
    r"|(?<![가-힣])([가-힣]{3,4})(?=[ \t]+[A-Za-z])"
)
# The same name shape in prose, only where the grammar points at a person:
# a recipient ("…에게"), an appointee ("대리인으로 …을"), a signer ("…의 서명").
_CONTEXT_KOREAN_NAME_RE = re.compile(
    r"(?<![가-힣])([가-힣]{3,4})(?=에게(?![가-힣]))"
    r"|[가-힣]{2,5}(?:인|자)(?:으)?로[ \t]+([가-힣]{3,4})(?=[을를](?![가-힣]))"
    r"|(?<![가-힣])([가-힣]{3,4})(?=의[ \t]+(?:[가-힣]+[ \t]+)?(?:서명|날인|인감|동의|승인|위임|이름|자료|서류|확인서|증명서|진술서))"
    # Addressed to ("… 앞으로"), through ("…를 통하여"), appointed as
    # ("…을 자문인으로 선임"), on behalf of ("…는 X를 대신하여"), on the
    # instruction of ("…가 X의 지시에"), a giver before a recipient
    # ("…이 Y에게"), and the first of a named pair ("… 및 Y의 이름").
    r"|(?<![가-힣])([가-힣]{3,4})(?=[ \t]+앞으로(?![가-힣]))"
    r"|(?<![가-힣])([가-힣]{3,4})(?=[을를][ \t]+통하여)"
    r"|(?<![가-힣])([가-힣]{3,4})(?=[을를][ \t]+[가-힣]{1,5}(?:인|자)(?:으)?로[ \t]+(?:선임|지명|임명|위촉))"
    r"|(?<![가-힣])([가-힣]{3,4})(?=[은는이가][ \t]+[^\n.]{1,30}?[을를][ \t]+대신하여)"
    r"|(?<![가-힣])([가-힣]{3,4})(?=[이가][ \t]+[^\n.]{1,30}?의[ \t]+지시에)"
    r"|(?<![가-힣])([가-힣]{3,4})(?=[이가][ \t]+[가-힣]{3,4}에게(?![가-힣]))"
    r"|(?<![가-힣])([가-힣]{3,4})(?=[ \t]+및[ \t]+[^\n.]{1,20}?의[ \t]+(?:이름|서명|날인))"
)
_SIGNATURE_KOREAN_PERSON_RE = re.compile(r"(?m)^([가-힣]{3,4})[ \t]*\n([^\n]+)")
_DASHED_KOREAN_PERSON_RE = re.compile(r"[—–-][ \t]+([가-힣]{3,4})(?=[ \t]*(?:\r?\n|$))")
# Chat / transcript turn labels ("요병민: …") — 3–4 syllables, not form labels.
_CHAT_SPEAKER_RE = re.compile(r"(?:(?<=\n)|^)([가-힣]{3,4})\s*:")
_CHAT_SPEAKER_DENY = frozenset(
    {
        "소유주", "건물주", "예금주", "세대주", "신고접수", "현장출동", "현장도착", "조사자", "작성자", "접수자", "수령자", "인수자", "인계자", "처리자", "목격자", "운전자", "동승자", "접수경찰관",
        "이메일", "연락처", "계좌번호", "청구취지", "작성일자", "배포일자", "시행일자",
        "생년월일", "주민번호", "참고사항", "문의하기", "신고인", "신고자", "피의자",
        "피해자", "신청인", "신청자", "고소인", "참고인", "용의자", "참석자",
        "보호자", "대리인", "기안자", "결재자", "검토자", "보고자", "민원인", "청구인",
        "여권번호", "운전면허", "계좌번호", "사업자번호", "주민등록",
        # Form / lease / payroll field labels that look like "Name:" turns.
        "임대기간", "임차기간", "계약기간", "보증기간", "유효기간", "근로기간",
        "월차임", "보증금", "목적물", "지급일", "입금일", "만기일", "개시일",
        "작성일", "계약일", "체결일", "생년월", "계좌명",
        "배송지", "수령지", "발송지", "보관소", "소재지",
    }
)
# Field-label suffixes: "임대기간" / "작성일자" are not chat speakers even when
# the first syllable is a surname (임, 작, …).
_CHAT_SPEAKER_FORM_SUFFIXES = (
    "기간", "일자", "번호", "주소", "금액", "일시", "사항", "여부", "방법",
    "내용", "조건", "취지", "차임", "보증금", "목적물",
    # Financial-statement headings ("금융부채:", "당기손익:"): an audit report
    # turned these into speakers, and propagation spread them 30 times.
    "부채", "자산", "자본", "비용", "수익", "손익", "채무", "채권", "이익", "손실",
    "현금", "회사", "부문", "계정", "평가", "차입", "주식", "지분", "충당",
)
_TEAM_ORG_RE = re.compile(
    r"(?<![가-힣])([가-힣]{2,12}(?:팀|본부|연구소|과학기술원))(?![가-힣])"
)
# Last word of a contract term glossed in English: "유지비(Maintenance Fee)", "주문서(Purchase Order)".
_TERM_HEADS = frozenset(
    "fee fees charge charges amount amounts ratio meeting meetings version invoice invoices period periods cost costs rate rates plan plans report reports "
    "payment payments deposit deposits interest tax taxes penalty penalties damages order orders agreement agreements contract contracts statement statements "
    "certificate certificates notice notices form forms list schedule date dates term terms condition conditions right rights obligation obligations product "
    "products service services software data information material materials equipment property properties asset assets share shares stock dividend capital loan "
    "loans debt collateral security guarantee insurance premium policy policies standard standards procedure procedures process audit review approval consent "
    "delivery acceptance inspection warranty liability breach default termination renewal extension assignment dispute arbitration mediation litigation judgment "
    "injunction remedy force majeure event events territory market sales revenue profit loss budget expense expenses allowance salary wage wages bonus pension "
    "leave holiday overtime office department committee board council party parties affiliate affiliates subsidiary subsidiaries number address account accounts "
    "summary draft copy original annex appendix exhibit clause section article number unit units quantity level target milestone deliverable deliverables".split())
_REVERSE_BILINGUAL_PERSON_RE = re.compile(
    r"(?<![A-Za-z])"
    r"(?:[A-Z][A-Za-z'’.-]*(?:[ \t]+(?:[A-Z]\.|[A-Z][A-Za-z'’.-]*)){1,4})"
    r"[ \t]*\([ \t]*"
    r"([가-힣]{2,5}(?:[ \t]+[가-힣]{2,5}){0,2})"
    r"[ \t]*\)"
)
_BILINGUAL_PERSON_RE = re.compile(
    r"(?<![가-힣])"
    r"([가-힣]{2,5}(?:[ \t]+[가-힣]{2,5}){0,2})"
    r"[ \t]*\([ \t]*"
    r"[A-Z][A-Za-z'’-]*(?:[ \t]+(?:[A-Z]\.|[A-Z][A-Za-z'’-]*)){1,4}"
    r"[ \t]*\)"
)
_LABELED_PERSON_RE = re.compile(
    rf"(?:수상후보자|후보자|성\s*명)(?:\s*[:：]\s*|\s+)({_KOREAN_NAME})"
    # The value sits on the label's line or the next one, never past a blank line.
    rf"|(?:이름|대표자|담당자|작성자)[ \t]*[:：][ \t]*(?:\r?\n[ \t]*)?({_KOREAN_NAME})"
)
# Titles and professions ("변호사가 검토했다" names no one).
_KOREAN_TITLE_WORDS = frozenset(
    "교수님 교수 여사 사모님 변호사 회장 대표 이사장 판사 목사 박사 검사 세무사 회계사 법무사 변리사 노무사".split()
)
_TITLED_PERSON_RE = re.compile(
    rf"(?<![가-힣])({_KOREAN_NAME})[ \t]*"
    # "대표자" is the representative field label, not the title "대표".
    rf"(?=교수님|교수|여사|사모님|변호사|위원장|위원(?!회)|회장|대표(?!자|적|하[는고며여]|한다|작|곡|팀|단|음식|메뉴|번호|전화|상품|브랜드|선수|기업|도시|명소)|이사장|판사|목사|박사|씨)"
)
_RELATION_PERSON_RE = re.compile(
    rf"(?:아내|남편|딸|아들|배우자|부친|모친|자녀)\s+"
    rf"({_KOREAN_NAME_TOKEN}[ \t]+{_KOREAN_NAME_TOKEN})"
    rf"(?=\s+(?:여사(?:님)?(?:은|는|이|가|의)?|씨|남\b|여\b|불명\b|\d+\s*세))"
)
_NAMED_ORG_RE = re.compile(
    r"(?<![가-힣])([가-힣A-Za-z][가-힣A-Za-z0-9·&().-]{1,35}"
    r"(?:국제법률대학원|법률센터|복지센터|대학교|대학원|연구원|센터|학교|협회|재단|병원|은행))"
    r"(?![가-힣])"
)
_COMPOUND_ORG_RE = re.compile(
    r"(?<![가-힣])([가-힣A-Za-z0-9·&().-]{2,30}"
    r"(?:대학교|대학원|대학|학교|센터|재단|병원|은행)[ \t]+"
    r"[가-힣A-Za-z0-9·&().-]{2,30}"
    r"(?:국제법률대학원|법률센터|복지센터|대학교|대학원|연구원|센터|학교|협회|재단|병원|은행))"
    r"(?![가-힣])"
)
_OPTIONAL_DEFINED_ALIAS = r"(?:\s*\(\s*이하\s*['\"“‘][^'\"”’]{1,20}['\"”’]\s*\))?"
_KO_PARTY = (
    rf"(?:{_LEGAL_ORG_PREFIX}\s*[가-힣A-Za-z0-9·&.-]{{2,24}}|[가-힣]{{2,4}})"
)
_KO_OR_LATIN_PARTY = rf"(?:{_KO_PARTY}|{_LATIN_NAME})"
_KO_PREAMBLE_RE = re.compile(
    rf"(?<![가-힣A-Za-z])({_KO_OR_LATIN_PARTY}){_OPTIONAL_DEFINED_ALIAS}"
    rf"\s*(?:과|와)\s+"
    rf"({_KO_OR_LATIN_PARTY}){_OPTIONAL_DEFINED_ALIAS}"
    rf"\s*(?:간에|사이에|사이의)"
)
_KR_PHONE_RE = re.compile(
    r"(?<!\d)(0\d{1,2}[ \t-]\d{3,4}[ \t-]\d{4})(?!\d)"
)
# 2-digit years appear in spoken DOB ("87년 8월 16일"); 4-digit remains primary.
_DATE_RE = re.compile(r"(?<!\d)(\d{2,4}\s*년\s*\d{1,2}\s*월\s*\d{1,2}\s*일)")
_MONTH_RE = re.compile(
    r"(?<!\d)(\d{2,4}\s*년\s*\d{1,2}\s*월)(?!\s*\d{1,2}\s*일)"
)
_DOTTED_DATE_RE = re.compile(
    r"(?<!\d)(\d{4}\.\d{1,2}(?:\.\d{1,2})?)(?![\d.])"
)
# Korean contracts space the dotted form: "2025. 3. 1." (trailing dot kept).
_SPACED_DOTTED_DATE_RE = re.compile(
    r"(?<!\d)((?:19|20)\d{2}\.[ \t]*\d{1,2}\.[ \t]*\d{1,2}\.?)(?!\d)"
)
_YEAR_RANGE_RE = re.compile(
    r"(?<!\d)((?:19|20)\d{2}\s*(?:[~～–—-])\s*(?:(?:19|20)\d{2}|현재))(?!\d)"
)
_AMOUNT_RE = re.compile(
    r"(?<![\d,.])((?:\d{1,3}(?:[,.]{1,2}\d{3})+|\d+)\s*원)"
)
# Contract sums written out in Hangul numerals after 금 ("금 오천만원정").
# A 만/억/조 unit is required, so "금 이원" style fragments stay out.
_HANGUL_AMOUNT_RE = re.compile(
    r"(?<![가-힣])금[ \t]*((?=[일이삼사오육칠팔구십백천만억조 \t]*[만억조])"
    r"[일이삼사오육칠팔구십백천만억조][일이삼사오육칠팔구십백천만억조 \t]*원정?)"
)
_RESIDENT_ID_RE = re.compile(r"(?<!\d)(\d{6}\s*-\s*[1-8]\d{6})(?!\d)")
_LABELED_RESIDENT_ID_RE = re.compile(
    r"(?:주민등록번호|외국인등록번호)\s*[:：-]?\s*((?:\d[ \t-]*){7,}\d)"
)
_DRIVER_ID_RE = re.compile(
    r"(?:운전면허번호|운전면허|면허번호|면허)\s*[:：]?\s*"
    r"(\d{2}-\d{2}-\d{6}-\d{2})"
)
_BARE_DRIVER_ID_RE = re.compile(
    r"(?<!\d)(\d{2}-\d{2}-\d{6}-\d{2})(?!\d)"
)
# Korean court case numbers ("2024가합12345", "2023다98765") name the
# matter, like an English docket number. Only real case-type codes count,
# so "2024년12월" is never one.
_COURT_CASE_CODES = (
    "가합|가단|가소|가기|카합|카단|카기|카명|카조|카담|카확|카공|카열|카정|"
    "고합|고단|고정|고약|구합|구단|드합|드단|느합|느단|즈합|즈단|회합|회단|회확|"
    "하합|하단|하면|개회|개확|타경|재가합|재나|재다|감고|감노|감도|비합|비단|"
    "나|다|라|마|그|머|노|도|모|로|오|보|초|누|두|무|부|르|므|브|스|허|후|흐|구|드"
)
_COURT_CASE_RE = re.compile(
    rf"(?<![\d가-힣])((?:19|20)\d{{2}}[ \t]?(?:{_COURT_CASE_CODES})[ \t]?\d{{1,7}})(?![\d가-힣])"
)
# Vehicle plates: "12가 3456", "123나4567".
_VEHICLE_PLATE_RE = re.compile(
    r"(?<![\d가-힣])(\d{2,3}[가-힣][ \t]?\d{4})(?![\d가-힣])"
)
_PLATE_SYLLABLES = frozenset("가나다라마거너더러머버서어저고노도로모보소오조구누두루무부수우주아바사자배하허호")
# Health insurance card number after its label ("건강보험증번호 1-2345678901").
_HEALTH_INSURANCE_RE = re.compile(
    r"건강\s*보험(?:증)?\s*(?:번호)?\s*[:：]?\s*(\d[\d-]{8,14}\d)(?![\d-])"
)
# Messenger handles after a messenger label ("카카오톡 ID: hanbit_ceo").
_MESSENGER_ID_RE = re.compile(
    r"(?:카카오톡|카톡|(?i:kakao(?:talk)?|telegram|wechat|line))[ \t]*(?i:ID|아이디)?[ \t]*[:：][ \t]*"
    r"([A-Za-z0-9][A-Za-z0-9._-]{2,29})"
)
# Disclosure tables put the holder in the cell after the role:
# "대표이사 | 박성민", "이사 | 이케빈기두" (a five-syllable mixed name).
# Report cover pages space the labels out: "대  표   이  사  : 주종완",
# "(성  명) 따이주푸" (a transliterated foreign name, so no surname check).
_SPACED_LABEL_PERSON_RE = re.compile(
    r"(?:(?:대\s*표\s*이\s*사|대\s*표\s*자)[ \t]*[:：]|\(\s*성\s*명\s*\))"
    r"[ \t]*(?:\n[ \t]*)*([가-힣]{2,5})(?![가-힣])"
)
_CELL_ROLE_PERSON_RE = re.compile(
    r"(?m)^[ \t]*(?:대표이사|대표자|대표집행임원|사내이사|사외이사|이사|감사|담당자명|담당자)[ \t]*\n"
    r"(?:[ \t]*\n)*[ \t]*([가-힣]{2,5})[ \t]*$"
)
# "생년월일 | 630207": a six- or eight-digit birth date in the next cell.
_CELL_BIRTH_DATE_RE = re.compile(
    r"생년월일[ \t]*[:：]?[ \t]*(?:\n[ \t]*)*(\d{6}(?:\d{2})?)(?!\d)"
)
# Amounts with a Korean unit: "3,289억원", "5천만원", "1.2조원".
_UNIT_AMOUNT_RE = re.compile(
    r"(?<![\d,.])((?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?[ \t]?(?:조|억|천만|백만|만|천)[ \t]?원)"
)
# A corporate registration number (7th digit 0) under a 등록번호 heading.
_CORPORATE_ID_RE = re.compile(r"(?<![\d-])(\d{6}-0\d{6})(?![\d-])")
# Shareholder tables list a company in the cell before its 사업자등록번호
# label ("삼영엔지니어링 | 사업자등록번호 | 137-81-08166"), with no 주식회사.
_CELL_BRN_ORG_RE = re.compile(
    r"(?m)^[ \t]*([가-힣A-Za-z0-9&·]{2,30})[ \t]*\n(?:[ \t]*\n)*[ \t]*(?:사업자등록번호|법인등록번호)[ \t]*$"
)
# Investment vehicles named without 주식회사: "블랙타이거 투자조합",
# "○○신기술사업투자조합".
_PARTNERSHIP_ORG_RE = re.compile(
    r"(?<![가-힣A-Za-z0-9])((?:(?![및등각본위그과와의][ \t])[가-힣][ \t]){0,2}[가-힣A-Za-z0-9·&]{1,25}(?:[ \t][가-힣]{1,3}){0,2}[ \t]?(?:신기술사업투자조합|투자[ \t]?조합|조합원조합))"
    r"(?=(?:은|는|이|가|을|를|의|과|와|에|로)?(?![가-힣]))"
)
# OCR puts a table row on one line: "이사 이케빈기두 최대주주", "최다 출자자 이채민 -".
# The next cell (another role, a number, a dash) closes the name.
_INLINE_ROLE_PERSON_RE = re.compile(
    r"(?:대표\s?이사|사내\s?이사|사외\s?이사|이사|감사|최다\s?출자자|대표\s?조합원|업무\s?집행\s?조합원)"
    r"[ \t\f]+([가-힣]{3,5})"
    r"(?=[ \t]+(?:최대\s?주주|대표|이사|감사|조합|-|\(|\d)|[ \t]*\(|[ \t]*$)",
    re.MULTILINE,
)
# Contract preamble: "갑 주식회사 한빛과 을 김민수 사이에". "을" is also a
# particle, so it counts as the party label only after a "갑" on the same
# line and right before "사이"/"간에" or a bracket.
_EUL_PARTY_PERSON_RE = re.compile(
    r"(?m)^[^\n]*(?<![가-힣])갑[ \t:：][^\n]*?(?<![가-힣])을[ \t]*[:：]?[ \t]+([가-힣]{2,4})"
    r"(?=[ \t]*(?:\(|사이|간에|간의))"
)
# Audit reports name the engagement partner in a fixed sentence:
# "…감사를 실시한 업무수행이사는 박동진입니다."
_ENGAGEMENT_PARTNER_RE = re.compile(
    r"업무\s*수행\s*이사(?:는|은)?\s*([가-힣](?:\s?[가-힣]){1,3}?)\s*(?:입\s*니\s*다|이다|이며|임\b)"
)
# OCR glues the signature label to the name and splits the name:
# "대표이사최 경수⏎2026 년". The line ends (or a date follows) right after.
_GLUED_SIGNATURE_RE = re.compile(
    r"대\s?표\s?이\s?사[ \t]*([" + "".join(sorted(_KOREAN_SURNAMES)) + r"][ \t]?[가-힣][ \t]?[가-힣])"
    r"(?=[ \t]*(?:\n|$|\d))"
)
# A role, then names joined by a middle dot: "독립이사 성상현·최천 및 감사 백창현",
# also in brackets: "위원 ( 성상현 ㆍ 최천 )".
_ROLE_NAME_LIST_RE = re.compile(
    r"(?:독립\s?이사|사외\s?이사|사내\s?이사|이사|감사|위원)(?:[ \t]+|[ \t]*\([ \t]*)"
    r"([가-힣]{2,4}(?:[ \t]?[·ㆍᆞ][ \t]?[가-힣]{2,4})+)(?![가-힣])"
)
# A name cell followed by its role cell: "성상현⏎위원(독립이사)".
_NAME_THEN_ROLE_CELL_RE = re.compile(
    r"(?m)^[ \t]*([가-힣]{3,4})[ \t]*\n(?:[ \t]*\n)*[ \t]*"
    r"(?=(?:위원장|위원|대표이사|사내이사|사외이사|독립이사|감사)(?:\(|[ \t]*$))"
)
_PASSPORT_RE = re.compile(
    r"(?:여권번호|여권)\s*[:：]?\s*"
    r"([MmSsRrOoDd](?:\d{3}[A-Za-z]\d{4}|\d{8}))"
)
_BARE_PASSPORT_RE = re.compile(
    r"(?<![A-Za-z0-9])([MmSsRrOoDd](?:\d{3}[A-Za-z]\d{4}|\d{8}))(?![A-Za-z0-9])"
)
# Korean bank account: common AAA-BB-CCCCCC (not 0-leading; phones are).
# A bank name counts as the label too ("신한은행 110-123-456789"), and may sit
# between the label and the number ("입금계좌: 신한은행 110-…"). NH-style
# numbers have four groups ("302-1234-5678-91").
_LABELED_BANK_ACCOUNT_RE = re.compile(
    r"(?:계좌번호|계좌|입금계좌|은행계좌|[가-힣]{1,6}(?:은행|뱅크|금고|농협|신협|증권)|우체국|농협|신협)\s*[:：]?\s*"
    r"(?:[가-힣]{1,6}(?:은행|뱅크|금고|증권)\s*)?"
    r"(\d{2,6}[-\s]?\d{2,6}[-\s]?\d{2,9}(?:-\d{2,6})?)(?![\d-])"
)
# Common domestic hyphen shapes (non-0 leading; phones are 0…).
_BARE_BANK_ACCOUNT_RE = re.compile(
    r"(?<!\d)("
    r"[1-9]\d{2}-\d{2}-\d{6}"  # 3-2-6
    r"|[1-9]\d{3}-\d{3}-\d{5,6}"  # 4-3-5/6
    r"|[1-9]\d{5}-\d{2}-\d{6}"  # 6-2-6
    r")(?!\d)"
)
_ID_LABEL_WINDOW = 24
_RRN_LABELS = ("주민등록번호", "주민번호")
_FRN_LABELS = ("외국인등록번호", "외국인번호", "FRN")
_DRIVER_LABELS = ("운전면허번호", "운전면허", "면허번호")
_PASSPORT_LABELS = ("여권번호", "여권", "passport")
# Hyphenated 사업자등록번호 (3-2-5). Checksum-gated in detect().
_BUSINESS_REG_RE = re.compile(r"(?<!\d)(\d{3}-\d{2}-\d{5})(?!\d)")
# Labeled bare or hyphenated 10-digit BRN (cue required for unhyphenated).
_LABELED_BUSINESS_REG_RE = re.compile(
    r"(?:사업자등록번호|사업자번호|사업자\s*등록\s*번호|"
    r"BRN|Business\s+Registration\s+Number)"
    r"\s*[은는]?\s*[:：]?\s*((?:\d{3}-\d{2}-\d{5})|\d{10})"
)
# Spaces and tabs only after the colon. A newline is the next field, so a
# blank "주소 :" must not capture "대표자 성명 : (인)" on the following line.
# The address ends where the next contact field starts on the same line
# ("주소: …테헤란로 152, 연락처 010-…"): that number is a phone, not address.
_CONTACT_FIELD = (
    r"(?:\(\s*)?(?:연락처|전\s*화(?:번호)?|휴대(?:폰|전화)|팩\s*스|이메일|홈\s*페\s*이\s*지|"
    r"[Ee]-?[Mm]ail|TEL|Tel|FAX|Fax)"
)
_ADDRESS_RE = re.compile(
    # "본점 소재지: …" (head office location) labels an address the same way.
    r"(?:주\s*소|주소지|소\s*재\s*지)\s*[:：-][ \t]*([^\n]{5,}?)"
    rf"(?=[ \t]*[,，;/]?[ \t]*{_CONTACT_FIELD}|[ \t]*(?:\n|$))"
)
# Road names may glue digits before 번길 ("산곡동로66번길"); district units
# before the road are optional ("하남시 산곡동로…"); trailing (동) kept.
_STREET_ADDRESS_RE = re.compile(
    # "서울시 송파구 …" abbreviates the city as well.
    r"(?<![가-힣])((?:서울(?:특별시|시)?|부산(?:광역시|시)?|대구(?:광역시|시)?|인천(?:광역시|시)?|"
    r"광주(?:광역시|시)?|대전(?:광역시|시)?|울산(?:광역시|시)?|세종(?:특별자치시|시)?|"
    r"경기(?:도)?|경북|경상북도|경남|경상남도|충북|충청북도|충남|충청남도|"
    r"전북(?:특별자치도)?|전라북도|전남|전라남도|강원(?:특별자치도|도)?|제주(?:특별자치도|도)?)"
    # Sejong has no districts: "세종특별자치시 한누리대로 2130".
    r"\s+(?:[가-힣]+(?:시|군|구)\s+|(?<=세종특별자치시\s)|(?<=세종시\s)|(?<=세종\s))(?:[가-힣0-9]+(?:시|군|구|읍|면|동)\s+){0,4}"
    r"[가-힣0-9·-]+(?:(?<!으)로|길)\d*(?:번길)?\s*\d+(?:-\d+)?"
    # "(동)" stays with the address; "(전 화)" is the next field's label.
    r"(?:\s*\((?![ \t]*(?:전\s*화|팩\s*스|홈\s*페\s*이\s*지|[Tt]el|[Ff]ax))[^)]*\))?"
    # Building/floor/unit after the comma. A named building block ("비동")
    # counts only with a floor or unit number, so prose such as "행동 강령"
    # after the comma is left alone.
    r"(?:\s*,\s*(?:(?:\d{1,4}|[가-힣A-Za-z]{1,3})동[ \t]+\d+\s*(?:층|호)(?:[ \t]+\d+\s*호)?"
    r"|\d{1,4}동|\d+\s*층(?:[ \t]+\d+\s*호)?|\d+\s*호))?)"
)


# District-level address: DART asks for "읍ㆍ면ㆍ동까지만" ("서울특별시 중구 수하동").
_DISTRICT_ADDRESS_RE = re.compile(
    # OCR may split the city: "서울 특별시 중구 수하동".
    r"(?<![가-힣])((?:서울\s?특별시|부산\s?광역시|대구\s?광역시|인천\s?광역시|광주\s?광역시|대전\s?광역시|"
    r"울산\s?광역시|세종\s?특별자치시|경기도|강원\s?특별자치도|강원도|충청북도|충청남도|전북\s?특별자치도|"
    r"전라북도|전라남도|경상북도|경상남도|제주\s?특별자치도)"
    r"\s+[가-힣]+(?:시|군|구)(?:\s+[가-힣]+구)?\s+[가-힣]+(?:동|읍|면|리)\d*(?:가)?)(?![가-힣])"
)


# Consonant classes shared by Hangul jamo and English letters, so a
# transliteration ("서머 하우스" / "summer house") can be told from a
# translation ("변경 명령" / "Change Order"): only the first keeps the sounds.
_CHOSEONG_CLASS = "KKNTTLMPPSSXJJJKTPH"  # X: silent ㅇ
_JONGSEONG_CLASS = ["", "K", "K", "K", "N", "N", "N", "T", "L", "L", "L", "L", "L", "L", "L", "L",
                    "M", "P", "P", "S", "S", "N", "J", "J", "K", "T", "P", "H"]
_LATIN_CLASS = [("tch", "J"), ("ch", "J"), ("sh", "S"), ("th", "T"), ("ph", "P"), ("ck", "K"), ("ng", "N")]
_LATIN_LETTER_CLASS = dict(zip("bpfvckqgxdtszjlrmnh", "PPPPKKKKKTTSSJLLMNH"))


_SURNAME_PARTICLES = frozenset("van der de von da di la le du des den ter del dos das bin al".split())


def _consonant_skeleton_hangul(hangul: str) -> str:
    out = []
    for ch in hangul:
        code = ord(ch) - 0xAC00
        if not 0 <= code < 11172:
            continue
        initial, final = _CHOSEONG_CLASS[code // 588], _JONGSEONG_CLASS[code % 28]
        out.append("" if initial == "X" else initial)
        out.append(final)
    return re.sub(r"(.)\1+", r"\1", "".join(out))


def _consonant_skeleton_latin(latin: str) -> str:
    word = latin.casefold()
    for pair, cls in _LATIN_CLASS:
        word = word.replace(pair, cls.lower() + "#")
    out = [_LATIN_LETTER_CLASS.get(ch, "") for ch in word]
    return re.sub(r"(.)\1+", r"\1", "".join(out))


def _sounds_alike(hangul: str, latin: str) -> bool:
    """True when the Hangul reads as a transliteration of the Latin."""
    from difflib import SequenceMatcher

    a, b = _consonant_skeleton_hangul(hangul), _consonant_skeleton_latin(latin)
    return bool(a and b) and SequenceMatcher(None, a, b).ratio() >= 0.6


def _span(
    text: str,
    match: re.Match[str],
    group: int,
    category: Category,
    confidence: float,
    source: Source,
) -> TextSpan:
    start, end = match.span(group)
    return TextSpan(
        start=start,
        end=end,
        text=text[start:end],
        category=category,
        confidence=confidence,
        sources=[source],
    )


def _emit_surface(
    text: str,
    start: int,
    end: int,
    category: Category,
    confidence: float,
    source: Source,
) -> TextSpan | None:
    if category is Category.PERSON:
        start, new_end = trim_korean_entity(text, start, end, category)
        surface = text[start:new_end]
    else:
        surface = _trim_trailing_particles(text[start:end].strip())
        new_end = start + len(surface)
    if len(surface) < 2:
        return None
    # Re-anchor if leading whitespace was stripped from a wider match.
    while start < new_end and text[start].isspace():
        start += 1
        surface = text[start:new_end]
    if text[start:new_end] != surface:
        idx = text.find(surface, start, end + 1)
        if idx < 0:
            return None
        start, new_end = idx, idx + len(surface)
    return TextSpan(
        start=start,
        end=new_end,
        text=surface,
        category=category,
        confidence=confidence,
        sources=[source],
    )


def _kr_phone_ok(value: str) -> bool:
    digits = re.sub(r"\D", "", value)
    return value.startswith("0") and 9 <= len(digits) <= 11


def _near_labels(text: str, start: int, labels: tuple[str, ...]) -> bool:
    head = text[max(0, start - _ID_LABEL_WINDOW) : start]
    return any(label in head for label in labels)


def _korean_resident_or_foreigner_ok(text: str, start: int, surface: str) -> bool:
    """Accept checksum-valid RRN/FRN, post-2020 random-serial shapes, or a
    nearby cue label (OCR-damaged IDs)."""
    digits = re.sub(r"\D", "", surface)
    if len(digits) != 13 or digits[6] not in "12345678":
        return False
    if checksums.korean_resident_or_foreigner_plausible(surface):
        return True
    labels = _RRN_LABELS if digits[6] in "1234" else _FRN_LABELS
    return _near_labels(text, start, labels)


_S = "[" + "".join(sorted(_KOREAN_SURNAMES)) + "]"
# A full name, also when a line break or a stray space falls inside it.
_COMPOUND = "(?:" + "|".join(sorted(_COMPOUND_SURNAMES)) + ")"
_BROKEN_NAME = rf"({_COMPOUND}[가-힣]{{1,2}}|{_S}[ \n]?[가-힣][ \n]?[가-힣])"
# Real but rare surnames that also start ordinary words ("피고", "부장"): safe only
# where the sentence says "the person in charge is …".
_RARE_S = "[피태예부사봉단승갈경감복시간]"
_RARE_START_WORDS = frozenset(
    "감독관 감독자 감사관 감사인 감리원 감리자 감정인 감정사 사무관 사무장 사무원 사업자 사업주 사용인 사회자 부서장 부원장 부위원 부단장 부팀장 "
    "부회장 부대표 부사장 부관장 부담금 부모님 부양자 경찰관 경비원 경호원 경영자 경영진 경리부 단체장 단장님 봉사자 승무원 승계인 승인자 예금주 예술가 "
    "예비역 예약자 예정자 피해자 피고인 피의자 피보험 피후견 간호사 간병인 간사장 시설장 시공사 시행사 시의원 복지사 빈자리 태권도".split())
_ROLE_BEFORE_NAME = (
    r"(?:대표이사|대표자|대표|담당자|담당의|주치의|집도의|책임자|관리자|인계자|인수자|접수자|작성자|검토자|승인자|상급자|상사|"
    r"보증인|채무자|채권자|임차인|임대인|매도인|매수인|배우자|보호자|대리인|수령인|신청인|수익자|피보험자|감사|팀장|원장|부장|과장)")
# "담당자는 피서연이고", "대표이사는 기수아이다": a role, then who holds it.
_ROLE_IS_NAME_RE = re.compile(
    rf"{_ROLE_BEFORE_NAME}[은는][ \t\n]+{_BROKEN_NAME[:-1]}|{_RARE_S}[ \n]?[가-힣][ \n]?[가-힣])(?=[ \n]?(?:이고|이며|이[ \n]?다|입니다|이라|이었|였))")
# "주치의 제갈민아에게서", "배우자 도아름, 010-…".
# "대표이사 옹기린이 서명하고", "보호자 감태윤에게": only a person signs or is handed things.
_ROLE_THEN_ACTING_NAME_RE = re.compile(
    rf"(?<![가-힣]){_ROLE_BEFORE_NAME}[ \t]+((?:{_S}|{_RARE_S})[가-힣]{{2}})(?=(?:에게서|에게|께서|께|이[ \t]+(?:서명|확인|동의|작성|날인|대표|참석)))")
_ROLE_THEN_NAME_RE = re.compile(
    r"(?<![가-힣])(?:주치의|담당의|집도의|배우자|보호자|책임자|인계자|상급자|접수자|작성자)[ \t]+" + _BROKEN_NAME.replace("[ \\n]?", "")
    + r"(?=(?:에게서|에게|에|은|는|이|가|을|를|의|과|와)?(?:[ \t]*[,./(\n]|[ \t]|$))")
# "담당 표지훈 / 02-6954-0183", "문의: …": a contact line names a person, then a number.
_CONTACT_NAME_RE = re.compile(
    rf"(?:(?<![가-힣])|(?<=상))(?:담당자?|문의|(?:비상[ \t]?)?연락처?|비상[ \t]?연락[ \t]?담당자)[은는]?[ \t]*[:：]?[ \t]*({_S}[가-힣]{{2}})(?=[ \t]*[/,|(]?[ \t]*(?:\+82|0\d))")
_JOB_TITLE = r"(?:과장|부장|차장|팀장|실장|이사|상무|전무|대리|주임|원장|소장|사장|대표|선임|책임|간사|총무)"
# "국승우 원무과장이", "설윤재 이사에게", "기수아 대표가".
_NAME_THEN_TITLE_RE = re.compile(
    rf"(?<![가-힣])({_COMPOUND}[가-힣]{{1,2}}|{_S}[가-힣]{{2}})[ \t]+(?:[가-힣]{{2,3}})?{_JOB_TITLE}"
    r"(?=(?:에게|께서|께|님|은|는|이|가|을|를|의|과|와)?(?:[ \t,.\n)]|$))")
_NOT_A_GIVEN_END = frozenset("부팀과실처국소장된한할인은는을를의로에들및등성적상내외간중별용팅링션")
_NEVER_A_NAME_END = frozenset("는을를의로에들및적팀과실처국팅링션")
_OCCUPATIONS = frozenset(
    "전문가 기술자 공무원 연구원 공급자 사용자 이용자 소유자 신청자 변호인 주관사 주최자 용역사 위탁사 도급인 고용주 "
    "제조사 공동인 임직원 전임자 후임자 선임자 명의자 추천자 지원자 지배인 전담자 정규직 계약직".split())
_EN_FIELD_KOREAN_NAME_RE = re.compile(
    rf"\b(?i:prepared|reviewed|approved|submitted|witnessed|signed)[ \t]+(?i:by)[ \t]*:?[ \t]*({_S}[가-힣]{{2}})(?![가-힣])")
# A Latin full name joined by a particle to a Korean one: "Ingrid Solheim과 함초아가".
_JOINED_TO_LATIN_NAME_RE = re.compile(
    rf"[A-Z][a-z]+[ \t]+[A-Z][a-z]+(?:과|와|,|및)[ \t]*({_S}[가-힣]{{2}})(?=[은는이가을를의과와](?![가-힣]))")
_COURT_RE = re.compile(r"(?<![가-힣])([가-힣]{2,4}(?:지방|고등|가정|행정|회생)법원(?:[ \t]?[가-힣]{2,4}지원)?)")
_LABELED_NUMBER_RE = re.compile(
    r"(?:문서|계약|환자|접수|관리|고객|증권|사건|주문|회원|증서|등록|신청|사원)[ \t]?번호[ \t]*[:：]?[ \t]*"
    r"((?=[A-Z0-9-]*\d)[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+)(?![A-Za-z0-9-])")
# A clinic's name glued to its kind. Short stems are people in office ("홍길동의원").
_CLINIC_RE = re.compile(r"(?<![가-힣])([가-힣]{4,12}(?:의원|한의원|치과|약국))(?=[은는이가을를의과와에](?![가-힣])|[^가-힣]|$)")
# With a shorter name only where the sentence says it is a place: "새벽숲의원에서".
_SHORT_CLINIC_RE = re.compile(r"(?<![가-힣])([가-힣]{2,3}(?:의원|한의원|치과|약국))(?=에서[ \t\n])")
_ASSEMBLY = ("국회의원", "시의원", "도의원", "구의원", "군의원", "상원의원", "하원의원", "비례대표의원")
_LATIN_KO_ORG_RE = re.compile(
    r"(?<![A-Za-z])((?:[A-Z][A-Za-z&.'-]*[ \t]+){1,4}(?:유한회사|주식회사|유한책임회사))(?![가-힣]{0,1}[ \t][가-힣A-Za-z]+\()")


def _spoken_cues(text: str) -> list[TextSpan]:
    """People, places and numbers that a neighbouring word gives away."""
    out: list[TextSpan] = []

    def add(match: re.Match[str], category: Category, confidence: float) -> None:
        out.append(_span(text, match, 1, category, confidence, Source.STRUCTURE))

    for pattern in (_ROLE_IS_NAME_RE, _ROLE_THEN_NAME_RE, _ROLE_THEN_ACTING_NAME_RE, _CONTACT_NAME_RE, _NAME_THEN_TITLE_RE,
                    _EN_FIELD_KOREAN_NAME_RE, _JOINED_TO_LATIN_NAME_RE):
        for match in pattern.finditer(text):
            name = re.sub(r"\s", "", match.group(1))
            if (name in _KOREAN_PERSON_COMMON_WORDS or name in _KOREAN_ROLE_ALIASES
                    or is_korean_role_word(name) or _PERSON_LABEL_WORD_RE.fullmatch(name)
                    or re.search(_JOB_TITLE + "$", name) or not _is_plausible_korean_person_surface(name)
                    or name in _OCCUPATIONS or name in _RARE_START_WORDS or name[-1] in _NEVER_A_NAME_END
                    or pattern is _NAME_THEN_TITLE_RE and name[-1] in _NOT_A_GIVEN_END):
                continue
            add(match, Category.PERSON, 0.9)
    for match in _COURT_RE.finditer(text):
        add(match, Category.JURISDICTION, 0.9)
    for match in _LABELED_NUMBER_RE.finditer(text):
        add(match, Category.ID, 0.95)
    for pattern in (_CLINIC_RE, _SHORT_CLINIC_RE):
        for match in pattern.finditer(text):
            if not match.group(1).endswith(_ASSEMBLY):
                add(match, Category.ORG, 0.9)
    for match in _LATIN_KO_ORG_RE.finditer(text):
        add(match, Category.ORG, 0.95)
    return out


class KoreanDetector:
    """Detect high-value Korean PII only when the syntax supplies a clear cue."""

    name = "korean"

    def detect(self, text: str) -> list[TextSpan]:
        from redactor.detection.unicode_fold import fold_for_detection, remap_spans
        from redactor.detection.patterns import _trailing_org_name

        source = text
        text, offset_map = fold_for_detection(text)
        if not _HANGUL_RE.search(text) and not _HANGUL_RE.search(source):
            return []

        spans: list[TextSpan] = []
        org_ranges: list[tuple[int, int]] = []

        def _add_org(full: TextSpan, short_name: str) -> None:
            spans.append(full)
            org_ranges.append((full.start, full.end))
            if len(short_name) < 2:
                return
            for start, end in _iter_korean_surface_hits(text, short_name):
                spans.append(
                    TextSpan(
                        start=start,
                        end=end,
                        text=short_name,
                        category=Category.ORG,
                        confidence=0.95,
                        sources=[Source.STRUCTURE],
                    )
                )

        suffix_matches = [m for m in _LEGAL_ORG_SUFFIX_RE.finditer(text)
                          if _is_plausible_suffix_org_name(m.group(2))
                          # "최대주주인 주식회사 …": a role ("which is the largest
                          # shareholder") before a prefix-form company, not its name.
                          and not re.fullmatch(r"[\d.,]+", m.group(2))
                          and not (_CLAUSE_BEFORE_COMPANY.fullmatch(m.group(2))
                                   and re.match(r"[ \t]+[가-힣A-Za-z]{2}", text[m.end(1):m.end(1) + 6]))
                          and m.group(2) not in _KOREAN_PERSON_COMMON_WORDS
                          and not (m.group(2).endswith("인") and m.group(2)[:-1] in _KOREAN_PERSON_COMMON_WORDS)
                          # Incorporation prose precedes a prefix company, not a suffix name.
                          and not (m.group(2) == "설립된" and re.search(
                              r"법(?:에)?\s*(?:따라|의하여)\s*$",
                              text[max(0, m.start(1) - 24):m.start(1)]))]
        for match in _LEGAL_ORG_RE.finditer(text):
            # A legal form already ending a company cannot start a second one in its following prose.
            if any(m.start(1) < match.start(1) < m.end(1) for m in suffix_matches):
                continue
            full = _emit_surface(
                text, *match.span(1), Category.ORG, 0.98, Source.STRUCTURE
            )
            if full is None:
                continue
            raw_name = match.group(3)
            short_name = _trim_trailing_particles(raw_name)
            if (
                raw_name in _KOREAN_PERSON_COMMON_WORDS
                or raw_name in _KOREAN_ROLE_ALIASES
                or raw_name in _CHAT_SPEAKER_DENY
                or
                short_name in _ATTACHED_PARTICLES
                or short_name in _KOREAN_ROLE_ALIASES
                or short_name in _KOREAN_ORG_NAME_NOISE
            ):
                continue
            _add_org(full, short_name)

        for match in suffix_matches:
            short_raw = match.group(2)
            if not _is_plausible_suffix_org_name(short_raw):
                continue
            full = _emit_surface(
                text, *match.span(1), Category.ORG, 0.98, Source.STRUCTURE
            )
            if full is None:
                continue
            short_name = _trim_trailing_particles(short_raw)
            _add_org(full, short_name)

        for match in _LEGAL_ORG_ABBREV_RE.finditer(text):
            # "주식수(주)", "총수(주)": in a share table "(주)" is the unit, not 주식회사.
            if re.search(r"\([ \t]?주[ \t]?\)$", match.group(0)) and re.search(r"(?:수|주식|주수)$", match.group(2)):
                continue
            short_raw = match.group(2)
            if not _is_plausible_suffix_org_name(short_raw):
                continue
            full = _emit_surface(
                text, *match.span(1), Category.ORG, 0.98, Source.STRUCTURE
            )
            if full is None:
                continue
            _add_org(full, _trim_trailing_particles(short_raw))

        for match in _LEGAL_ORG_MARK_PREFIX_RE.finditer(text):
            name = _prefix_company_name(match.group(2))
            if len(name) < 2 or not _is_plausible_suffix_org_name(name):
                continue
            end = match.start(2) + len(name)
            full = _emit_surface(
                text, match.start(1), end, Category.ORG, 0.98, Source.STRUCTURE
            )
            if full is None:
                continue
            _add_org(full, name)

        for match in _DEFINED_ALIAS_RE.finditer(text):
            entity_start, entity_end = match.span(1)
            entity = text[entity_start:entity_end]
            contained_in_org = any(
                a <= entity_start and entity_end <= b for a, b in org_ranges
            )
            entity_is_org = (contained_in_org or entity.startswith(_KOREAN_ORG_PREFIXES)
                             or _trailing_org_name(entity))
            # Curly-quote support is for confirmed companies, not legal definitions.
            if not entity_is_org and text[match.start(2) - 1] in "“‘":
                continue
            # "금액(이하 "순자산총액")" defines a figure, not a party. A real
            # head is a company already found, a Hangul personal name, or a
            # Latin name such as "Helen Carter".
            latin_name = re.fullmatch(_LATIN_NAME, entity.strip()) is not None
            if (
                not entity_is_org
                and not latin_name
                and not (_is_plausible_korean_person_surface(entity) and _korean_full_name_shape(entity))
            ):
                continue
            category = Category.ORG if entity_is_org else Category.PERSON
            if not contained_in_org:
                spans.append(
                    _span(
                        text,
                        match,
                        1,
                        category,
                        0.95,
                        Source.STRUCTURE,
                    )
                )
            alias = match.group(2).strip()
            if _is_distinctive_korean_alias(alias):
                for start, end in _iter_korean_surface_hits(text, alias):
                    spans.append(
                        TextSpan(
                            start=start,
                            end=end,
                            text=alias,
                            category=category,
                            confidence=0.9,
                            sources=[Source.STRUCTURE],
                        )
                    )

        for pattern in (_LABELED_PERSON_SIMPLE_RE, _LABELED_PAYEE_RE, _EN_LABELED_KOREAN_PERSON_RE):
            for match in _relabel_finditer(pattern, text):
                start, end = trim_korean_entity(text, *match.span(1), Category.PERSON)
                # "어진솔도", "김지은은": the greedy name took a particle.
                if (end - start == 4 and text[end - 1] in "도만은는이가을를의과와"
                        and _korean_full_name_shape(text[start:end - 1])):
                    end -= 1
                name = text[start:end]
                if (
                    len(name) < 2
                    or name in _KOREAN_ROLE_ALIASES
                    or name in _KOREAN_PERSON_COMMON_WORDS
                    or _trim_trailing_particles(name) in _ROLE_PROSE_NOUNS
                    or _PERSON_LABEL_WORD_RE.fullmatch(_trim_trailing_particles(name))
                    or not _is_plausible_korean_person_surface(name)
                    or (pattern is _LABELED_PERSON_SIMPLE_RE
                        and not re.search(r"[:：]", text[match.start():match.start(1)])
                        and not _colonless_label_name(name[:-1] if name.endswith("의") else name))
                ):
                    continue
                if any(a <= start and end <= b for a, b in org_ranges):
                    continue
                spans.append(
                    TextSpan(
                        start=start,
                        end=end,
                        text=text[start:end],
                        category=Category.PERSON,
                        confidence=0.95,
                        sources=[Source.STRUCTURE],
                    )
                )

        for match in _SPACED_KOREAN_NAME_RE.finditer(text):
            joined = re.sub(r"\s", "", match.group(1))
            # "이 사 회" is a spaced-out heading, not a person.
            if (
                any(a <= match.start(1) < b for a, b in org_ranges)
                or joined in _KOREAN_PERSON_COMMON_WORDS
                or joined in _KOREAN_ROLE_ALIASES
                or _PERSON_LABEL_WORD_RE.fullmatch(joined)
                or not is_korean_entity_candidate(joined, Category.PERSON, person_context=True)
            ):
                continue
            spans.append(_span(text, match, 1, Category.PERSON, 0.9, Source.STRUCTURE))

        for pattern in (_NARRATIVE_KOREAN_PERSON_RE, _SIGNATURE_KOREAN_PERSON_RE, _DASHED_KOREAN_PERSON_RE):
            for match in pattern.finditer(text):
                name = match.group(1)
                if (name in _CHAT_SPEAKER_DENY or name.endswith(_CHAT_SPEAKER_FORM_SUFFIXES)
                        or name in _KOREAN_TITLE_WORDS or _PERSON_LABEL_WORD_RE.fullmatch(name)
                        or not is_korean_entity_candidate(name, Category.PERSON, person_context=True)
                        or any(a <= match.start(1) < b for a, b in org_ranges)):
                    continue
                if pattern is _SIGNATURE_KOREAN_PERSON_RE and not _trailing_org_name(match.group(2)):
                    continue
                if pattern is _DASHED_KOREAN_PERSON_RE and not _trailing_org_name(text[:match.start()].split("\n")[-1].strip()):
                    continue
                spans.append(_span(text, match, 1, Category.PERSON, 0.9, Source.STRUCTURE))

        # Between delimiters no particle can follow, so a name may end in a
        # particle-like syllable ("가은"); "서" stays out ("지원서", "고지서").
        standalone_finals = _GIVEN_SYLLABLES - {"서"}
        shaped = [(m, 1, standalone_finals) for m in _STANDALONE_KOREAN_NAME_RE.finditer(text)]
        shaped += [(m, m.lastindex, _GIVEN_FINAL_SYLLABLES) for m in _EMBEDDED_KOREAN_NAME_RE.finditer(text)]
        shaped += [(m, m.lastindex, _GIVEN_FINAL_SYLLABLES) for m in _CONTEXT_KOREAN_NAME_RE.finditer(text)]
        for match, group, finals in shaped:
            name = match.group(group)
            given = name[2:] if name[:2] in _COMPOUND_SURNAMES else name[1:]
            if (
                len(given) != 2
                or (name[:2] not in _COMPOUND_SURNAMES and name[0] not in _KOREAN_SURNAMES)
                or given[0] not in _GIVEN_SYLLABLES
                or given[1] not in finals
                or name in _CHAT_SPEAKER_DENY
                or name in _KOREAN_ROLE_ALIASES
                or name in _KOREAN_PERSON_COMMON_WORDS
                or not is_korean_entity_candidate(name, Category.PERSON, person_context=True)
                or any(a <= match.start(group) < b for a, b in org_ranges)
                # "원리인/대리인", "고용주/직원": a word paired by a slash with
                # a role noun is itself a role.
                or _slash_paired_with_role(text, match.end(group))
            ):
                continue
            spans.append(_span(text, match, group, Category.PERSON, 0.85, Source.STRUCTURE))

        for match in _CHAT_SPEAKER_RE.finditer(text):
            name = match.group(1)
            if (
                name in _CHAT_SPEAKER_DENY
                or name in _KOREAN_ROLE_ALIASES
                or name.endswith(_CHAT_SPEAKER_FORM_SUFFIXES)
                or name[0] not in _KOREAN_SURNAMES
                or not _is_plausible_korean_person_surface(name)
                # "인수자: 홍길동" is a role field, not a speaker turn.
                or _LABELED_PERSON_SIMPLE_RE.match(text, match.start(1))
            ):
                continue
            spans.append(
                _span(text, match, 1, Category.PERSON, 0.9, Source.STRUCTURE)
            )

        for match in _TEAM_ORG_RE.finditer(text):
            surface = match.group(1)
            if (
                len(surface) < 3
                or surface in _KOREAN_GENERIC_ORGS
                or surface in _KOREAN_ORG_NAME_NOISE
            ):
                continue
            org = _span(text, match, 1, Category.ORG, 0.9, Source.STRUCTURE)
            spans.append(org)
            org_ranges.append((org.start, org.end))

        from redactor.detection.korean_names import (
            iter_hangul_hanja_pairs,
            iter_standalone_hanja_names,
        )

        for hangul_span, hanja_span, hangul, hanja in iter_hangul_hanja_pairs(text):
            for start, end, surface in (
                (*hangul_span, hangul),
                (*hanja_span, hanja),
            ):
                spans.append(
                    TextSpan(
                        start=start,
                        end=end,
                        text=surface,
                        category=Category.PERSON,
                        confidence=0.96,
                        sources=[Source.STRUCTURE],
                    )
                )
        for start, end, _hangul in iter_standalone_hanja_names(text):
            spans.append(
                TextSpan(
                    start=start,
                    end=end,
                    text=text[start:end],
                    category=Category.PERSON,
                    confidence=0.9,
                    sources=[Source.STRUCTURE],
                )
            )

        # Hangul (Romanization) / Romanization (Hangul) bilingual person forms.
        from redactor.detection.precision import looks_distinctive
        from redactor.detection.patterns import _NAME_CUES

        def latin_is_caption(latin, match):
            tokens = latin.split()
            if len(tokens) < 2:
                return False
            tail = tokens[-1].casefold()
            noun = tail[:-3] + 'y' if tail.endswith('ies') else tail.removesuffix('s')
            prefix = text[max(0, match.start()-40):match.start()]
            explicit_name_field = re.search(
                r'(?<![A-Za-z])(?:' + '|'.join(re.escape(cue) for cue in _NAME_CUES) + r')\s*[:：]\s*$',
                prefix, re.IGNORECASE)
            return (tokens[0].casefold() in _BILINGUAL_CAPTION_MODIFIERS
                    and noun in _BILINGUAL_CAPTION_NOUNS and not looks_distinctive(latin)
                    and not explicit_name_field and not has_korean_person_context(text, *match.span()))

        def is_bilingual_prose(hangul, latin, match):
            words = hangul.split()
            numbered = (re.fullmatch(r"M{0,3}(?:CM|CD|D?C{0,3})(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3})", latin, re.IGNORECASE)
                        and (latin.islower() or latin.isupper())
                        and (len(words) != 1 or not is_korean_entity_candidate(hangul, Category.PERSON)
                             or hangul in {"또는", "내지", "및", "조건", "사항", "해당", "항목",
                                           "전항", "조항", "다음", "아래", "상기"}))
            definition = (_trim_trailing_particles(''.join(words)),
                          ''.join(latin.split()).casefold().replace('’', "'")) in _BILINGUAL_LEGAL_PAIRS
            return (numbered or definition) and not has_korean_person_context(text, *match.span())

        def is_glossary_pair(hangul, latin, match):
            """"변경 명령(Change Order)", "수탁자(Affiliates)": the English is
            ordinary vocabulary and the Korean translates it rather than
            sounding it out, so the pair glosses a contract term. A full
            Korean name ("김민준 (Julian Copy)"), a name label ("성명:"), a
            transliteration ("서머 하우스 (summer house)"), an acronym
            ("EEA") or a short romanized name ("Mi", "Rose Lee") keeps it."""
            from redactor.detection.korean_given import _COMMON
            from redactor.detection.patterns import _CONTEXT_GIVEN_NAMES

            words = latin.split()
            prefix = text[max(0, match.start() - 40):match.start()]
            labelled = re.search(
                r'(?<![A-Za-z])(?:' + '|'.join(re.escape(cue) for cue in _NAME_CUES)
                + r'|성명|이름)\s*[:：]\s*$', prefix, re.IGNORECASE)
            joined = "".join(hangul.split())
            if (len(words) > 1 and words[-1].lower() in _TERM_HEADS and joined[1:] not in _COMMON
                    and words[0].lower() not in _CONTEXT_GIVEN_NAMES and not labelled
                    and not has_korean_person_context(text, *match.span())
                    and not _sounds_alike(hangul, latin)):
                return True
            if not words or any(len(w) < 4 for w in words) or re.fullmatch(r"[A-Z]{2,6}", latin.strip()):
                return False
            # "공급자", "수탁자", "대리인": a role suffix makes a role noun
            # even when the first syllable is also a surname.
            full_name = _korean_full_name_shape(joined) and not (len(joined) == 3 and joined[-1] in "자인사원")
            return (not looks_distinctive(latin) and not labelled
                    and not full_name
                    and not has_korean_person_context(text, *match.span())
                    and not _sounds_alike(hangul, latin))

        def pair_span(start, end, category=Category.PERSON):
            return TextSpan(start=start, end=end, text=text[start:end], category=category,
                            confidence=0.95, sources=[Source.STRUCTURE])

        def name_part(start, end, latin):
            """The last words of the Hangul side, one per Latin word, so a connective or
            subject in front of the name ("그러나 시네오스 헬스") is not
            taken with it."""
            words = list(re.finditer(r"\S+", text[start:end]))
            keep = len(latin.split())
            # An acronym stands for every word before it ("유럽 경제 지역(EEA)").
            if keep < 1 or re.fullmatch(r"[A-Z]{2,6}", latin.strip()):
                return start, end
            # A Korean full name is one word however many it romanizes to
            # ("증인 홍길동(Hong Gildong)"): the role word before it is a label.
            if (len(words) > 1 and _korean_full_name_shape(words[-1].group(0))
                    and all(is_korean_role_word(w.group(0)) for w in words[:-1])):
                return start + words[-1].start(), end
            if len(words) <= keep:
                return start, end
            return start + words[-keep].start(), end

        for match in re.finditer(
            r"(?<![가-힣])([가-힣]{2,4}(?:\s+[가-힣]{2,4}){0,2})\s*[（(]\s*"
            r"([A-Za-z][A-Za-z'’\-\s]{1,40}?)\s*[）)]",
            text,
        ):
            if is_bilingual_prose(match.group(1), match.group(2), match):
                continue
            if is_glossary_pair(match.group(1), match.group(2), match):
                continue
            # An initialism glosses an agency or a term ("유럽 의약품 기구 (EMA)"),
            # never a person's name.
            # A capitalized romanization ("미미 (MIMI)") sounds like its Hangul.
            # A region ("유럽 경제 지역 (EEA)") is a place, not an organization.
            category = Category.PERSON
            latin_side = match.group(2).strip()
            # "특별위원회 설치 (ii)", "설비투자(Capex)": a list numeral or a
            # translated term in brackets, not a romanized name.
            alike = (_sounds_alike(match.group(1).split()[-1], latin_side)
                     or _sounds_alike(match.group(1), latin_side))
            full_name = _korean_full_name_shape(match.group(1).split()[-1])
            # An explicit name field ("성명: 명령 (Injunction)") keeps the pair
            # whatever it means: the label says it is a person.
            if re.search(r"(?:성\s*명|이\s*름|성함|(?i:name))\s*[:：]\s*$",
                         text[max(0, match.start() - 20):match.start()]):
                alike = True
            if not alike and not full_name and (
                    len(latin_side) <= 2 or re.fullmatch(r"(?i)[ivxlc]{1,6}", latin_side)):
                continue
            if (re.fullmatch(r"[A-Z]{2,6}", latin_side)
                    and not _sounds_alike(match.group(1), match.group(2))):
                category = (Category.JURISDICTION if match.group(1).split()[-1] in _KOREAN_REGION_TAILS
                            else Category.ORG)
            elif not alike and not full_name:
                continue
            spans.append(pair_span(*name_part(*match.span(1), match.group(2)), category))
            if not latin_is_caption(match.group(2), match):
                spans.append(_span(text, match, 2, category, 0.95, Source.STRUCTURE))
        for match in re.finditer(
            r"(?<![A-Za-z])([A-Za-z][A-Za-z'’\-\s]{1,40}?)\s*[（(]\s*"
            r"([가-힣]{2,4}(?:\s+[가-힣]{2,4}){0,2})\s*[）)]",
            text,
        ):
            if is_bilingual_prose(match.group(2), match.group(1), match):
                continue
            # A capitalized name ends the run: leading prose words ("between
            # Acme and Syneos Health") are not part of it.
            latin_start, latin_end = match.span(1)
            words = list(re.finditer(r"\S+", text[latin_start:latin_end]))
            capitalized = 0
            for word in reversed(words):
                # Surname particles stay inside a name ("Kim van der Hoeven").
                if not word.group(0)[0].isupper() and word.group(0) not in _SURNAME_PARTICLES:
                    break
                capitalized += 1
            while capitalized and words[-capitalized].group(0) in _SURNAME_PARTICLES:
                capitalized -= 1
            if 0 < capitalized < len(words):
                latin_start += words[-capitalized].start()
            if is_glossary_pair(match.group(2), text[latin_start:latin_end], match):
                continue
            if not latin_is_caption(text[latin_start:latin_end], match):
                spans.append(pair_span(latin_start, latin_end))
            spans.append(_span(text, match, 2, Category.PERSON, 0.95, Source.STRUCTURE))

        for match in _KO_PREAMBLE_RE.finditer(text):
            for group in (1, 2):
                party = _emit_surface(
                    text, *match.span(group), Category.PERSON, 0.95, Source.STRUCTURE
                )
                if party is None:
                    continue
                if party.text.startswith(_KOREAN_ORG_PREFIXES) or any(
                    a <= party.start and party.end <= b for a, b in org_ranges
                ):
                    party = TextSpan(
                        start=party.start,
                        end=party.end,
                        text=party.text,
                        category=Category.ORG,
                        confidence=0.95,
                        sources=[Source.STRUCTURE],
                    )
                    org_ranges.append((party.start, party.end))
                elif any("A" <= ch <= "Z" or "a" <= ch <= "z" for ch in party.text):
                    pass  # Latin party name from hybrid preamble
                elif (
                    party.text in _KOREAN_ROLE_ALIASES
                    or "".join(party.text.split()) in _KOREAN_DOCUMENT_NOUNS
                    or not _is_plausible_korean_person_surface(party.text)
                ):
                    continue
                spans.append(party)

        for pattern in (_BILINGUAL_PERSON_RE, _REVERSE_BILINGUAL_PERSON_RE):
            for match in pattern.finditer(text):
                latin = re.sub(r"[가-힣()（）]", "", match.group(0)).strip()
                if is_bilingual_prose(match.group(1), latin, match):
                    continue
                if is_glossary_pair(match.group(1), latin, match):
                    continue
                start, end = name_part(*match.span(1), latin)
                spans.append(TextSpan(start=start, end=end, text=text[start:end], category=Category.PERSON,
                                      confidence=0.98, sources=[Source.STRUCTURE]))

        for pattern in (_LABELED_PERSON_RE, _RELATION_PERSON_RE):
            for match in pattern.finditer(text):
                group = next(
                    (i for i in range(1, (match.lastindex or 0) + 1) if match.group(i)),
                    1,
                )
                person = match.group(group).strip()
                # "성명 | 채무자와의 관계": the next column header, not a name.
                if re.search(r"의\s", person) or any(
                    _trim_trailing_particles(w) in _KOREAN_PERSON_COMMON_WORDS for w in person.split()
                ):
                    continue
                # "성명: 김지은입니다": the copula is not part of the name.
                for ending in ("입니다", "이며", "이고"):
                    if person.endswith(ending) and _korean_full_name_shape(person[: -len(ending)]):
                        person = person[: -len(ending)]
                        break
                if not _is_plausible_korean_person_surface(person):
                    continue
                start = match.start(group)
                end = start + len(person)
                spans.append(
                    TextSpan(
                        start=start,
                        end=end,
                        text=text[start:end],
                        category=Category.PERSON,
                        confidence=0.95,
                        sources=[Source.STRUCTURE],
                    )
                )

        for match in _TITLED_PERSON_RE.finditer(text):
            # "위원" (member) is ordinary prose ("이해관계가 없는 위원", "위원회가
            # 정한 위원"); before it only a three-syllable full name counts.
            if re.match(r"[ \t]*위원(?!장)", text[match.end(1):]):
                last = _trim_trailing_particles(match.group(1).split()[-1]) if match.group(1).split() else ""
                if not (len(last) == 3 and _korean_full_name_shape(last)
                        and last not in _KOREAN_PERSON_COMMON_WORDS):
                    continue
            trimmed = _trim_titled_person_candidate(text, *match.span(1))
            if trimmed is None:
                # The firm named before the title is still redacted, as an org.
                # Keep a leading legal form with its name ("주식회사 한빛").
                words = match.group(1).split()
                keep = 2 if len(words) > 1 and words[-2] in ("주식회사", "유한회사", "법무법인") else 1
                tail = " ".join(words[-keep:])
                if tail and _titled_candidate_is_company(tail):
                    org_start = match.start(1) + match.group(1).rfind(tail)
                    spans.append(TextSpan(
                        start=org_start, end=org_start + len(tail), text=tail,
                        category=Category.ORG, confidence=0.9, sources=[Source.STRUCTURE],
                    ))
                continue
            start, end = trimmed
            spans.append(
                TextSpan(
                    start=start,
                    end=end,
                    text=text[start:end],
                    category=Category.PERSON,
                    confidence=0.95,
                    sources=[Source.STRUCTURE],
                )
            )

        for pattern in (_COMPOUND_ORG_RE, _NAMED_ORG_RE):
            for match in pattern.finditer(text):
                organization = _span(
                    text, match, 1, Category.ORG, 0.9, Source.STRUCTURE
                )
                if organization.text in _PUBLIC_BODIES:
                    continue
                # "관광협회\n중앙회" is one name. The suffix match ends at 협회.
                if re.match(r"\s*중앙회", text[organization.end :]):
                    continue
                if is_korean_entity_candidate(organization.text, Category.ORG):
                    spans.append(organization)

        for match in _KR_PHONE_RE.finditer(text):
            if _kr_phone_ok(match.group(1)):
                spans.append(
                    _span(text, match, 1, Category.PHONE, 0.95, Source.REGEX)
                )

        # Behind its label the number is redacted even when the checksum fails:
        # a typo or OCR misread must not leave a business number readable.
        for match in _LABELED_BUSINESS_REG_RE.finditer(text):
            ok = checksums.korean_business_reg_ok(match.group(1))
            spans.append(_span(text, match, 1, Category.GOV_ID, 0.99 if ok else 0.9, Source.REGEX))
        for match in _BUSINESS_REG_RE.finditer(text):
            if checksums.korean_business_reg_ok(match.group(1)):
                spans.append(
                    _span(text, match, 1, Category.GOV_ID, 0.95, Source.REGEX)
                )

        from redactor.detection.dates import classify_date, has_personal_date_cue

        for pattern, confidence in (
            (_DATE_RE, 0.98),
            (_MONTH_RE, 0.9),
            (_DOTTED_DATE_RE, 0.95),
            (_SPACED_DOTTED_DATE_RE, 0.95),
            (_YEAR_RANGE_RE, 0.9),
        ):
            for match in pattern.finditer(text):
                start, end = match.span(1)
                surface = text[start:end]
                year_token = surface.split("년", 1)[0].strip()
                # Two-digit years are spoken DOB only; require a personal cue.
                if year_token.isdigit() and len(year_token) == 2:
                    if pattern is _YEAR_RANGE_RE:
                        continue
                    if not has_personal_date_cue(text, start, end):
                        continue
                spans.append(
                    TextSpan(
                        start=start,
                        end=end,
                        text=surface,
                        category=classify_date(text, start, end),
                        confidence=confidence,
                        sources=[Source.REGEX],
                    )
                )

        for match in _AMOUNT_RE.finditer(text):
            if _won_amount_is_par(text, match.start(1)):
                continue
            spans.append(_span(text, match, 1, Category.AMOUNT, 0.98, Source.REGEX))
        for match in _HANGUL_AMOUNT_RE.finditer(text):
            spans.append(_span(text, match, 1, Category.AMOUNT, 0.95, Source.REGEX))

        for match in _RESIDENT_ID_RE.finditer(text):
            if _korean_resident_or_foreigner_ok(text, match.start(1), match.group(1)):
                surface = match.group(1)
                conf = (
                    0.99
                    if (
                        checksums.korean_resident_id_ok(surface)
                        or checksums.korean_foreigner_id_ok(surface)
                    )
                    else 0.88
                )
                spans.append(
                    _span(text, match, 1, Category.GOV_ID, conf, Source.REGEX)
                )
        for match in _LABELED_RESIDENT_ID_RE.finditer(text):
            spans.append(_span(text, match, 1, Category.GOV_ID, 0.95, Source.REGEX))

        for match in _DRIVER_ID_RE.finditer(text):
            if checksums.korean_driver_license_ok(match.group(1)):
                spans.append(
                    _span(text, match, 1, Category.GOV_ID, 0.99, Source.REGEX)
                )
        for match in _UNIT_AMOUNT_RE.finditer(text):
            spans.append(_span(text, match, 1, Category.AMOUNT, 0.95, Source.REGEX))
        for match in _CELL_BIRTH_DATE_RE.finditer(text):
            digits = match.group(1)
            yy, mm, dd = (digits[:2], digits[2:4], digits[4:6]) if len(digits) == 6 else (digits[2:4], digits[4:6], digits[6:8])
            if 1 <= int(mm) <= 12 and 1 <= int(dd) <= 31:
                spans.append(_span(text, match, 1, Category.DATE, 0.9, Source.STRUCTURE))
        for match in _CORPORATE_ID_RE.finditer(text):
            if re.search(r"등록\s?번호|registration", text[max(0, match.start() - 300):match.start()], re.IGNORECASE):
                spans.append(_span(text, match, 1, Category.GOV_ID, 0.9, Source.REGEX))
        for match in _DISTRICT_ADDRESS_RE.finditer(text):
            spans.append(_span(text, match, 1, Category.ADDRESS, 0.85, Source.REGEX))
        for match in _PARTNERSHIP_ORG_RE.finditer(text):
            spans.append(_span(text, match, 1, Category.ORG, 0.9, Source.STRUCTURE))
        for match in _CELL_BRN_ORG_RE.finditer(text):
            name = match.group(1)
            if name not in _KOREAN_PERSON_COMMON_WORDS and not _PERSON_LABEL_WORD_RE.fullmatch(name) \
                    and name not in ("성명", "명칭", "구분", "회사명"):
                spans.append(_span(text, match, 1, Category.ORG, 0.9, Source.STRUCTURE))
        for match in _ROLE_NAME_LIST_RE.finditer(text):
            base = match.start(1)
            for part in re.finditer(r"[가-힣]{2,4}", match.group(1)):
                name = part.group(0)
                if (name[0] in _KOREAN_SURNAMES and name not in _KOREAN_PERSON_COMMON_WORDS
                        and name not in _KOREAN_ROLE_ALIASES):
                    spans.append(TextSpan(start=base + part.start(), end=base + part.end(), text=name,
                                          category=Category.PERSON, confidence=0.9, sources=[Source.STRUCTURE]))
        for match in _NAME_THEN_ROLE_CELL_RE.finditer(text):
            name = match.group(1)
            if (name[0] in _KOREAN_SURNAMES and name not in _KOREAN_PERSON_COMMON_WORDS
                    and not _PERSON_LABEL_WORD_RE.fullmatch(name)
                    and _is_plausible_korean_person_surface(name)):
                spans.append(_span(text, match, 1, Category.PERSON, 0.9, Source.STRUCTURE))
        for pattern in (_ENGAGEMENT_PARTNER_RE, _GLUED_SIGNATURE_RE):
            for match in pattern.finditer(text):
                name = re.sub(r"\s", "", match.group(1))
                if (name[0] in _KOREAN_SURNAMES and name not in _KOREAN_PERSON_COMMON_WORDS
                        and _trim_trailing_particles(name) not in _ROLE_PROSE_NOUNS):
                    # "glued": OCR fused the name to its label or copula, so the
                    # engine's mid-word check must not drop it.
                    spans.append(_span(text, match, 1, Category.PERSON, 0.9, Source.STRUCTURE)
                                 .model_copy(update={"subtype": "glued"}))
        for match in _EUL_PARTY_PERSON_RE.finditer(text):
            name = match.group(1)
            if (name[0] in _KOREAN_SURNAMES and name not in _KOREAN_PERSON_COMMON_WORDS
                    and _is_plausible_korean_person_surface(name)):
                spans.append(_span(text, match, 1, Category.PERSON, 0.9, Source.STRUCTURE))
        for match in _INLINE_ROLE_PERSON_RE.finditer(text):
            name = match.group(1)
            if (name[0] in _KOREAN_SURNAMES and name not in _KOREAN_PERSON_COMMON_WORDS
                    and _trim_trailing_particles(name) not in _ROLE_PROSE_NOUNS
                    and not _PERSON_LABEL_WORD_RE.fullmatch(name)
                    and (len(name) == 5 or _is_plausible_korean_person_surface(name))):
                spans.append(_span(text, match, 1, Category.PERSON, 0.9, Source.STRUCTURE))
        for match in _SPACED_LABEL_PERSON_RE.finditer(text):
            name = match.group(1)
            if name not in _KOREAN_PERSON_COMMON_WORDS and not _PERSON_LABEL_WORD_RE.fullmatch(name):
                spans.append(_span(text, match, 1, Category.PERSON, 0.9, Source.STRUCTURE))
        for match in _CELL_ROLE_PERSON_RE.finditer(text):
            name = match.group(1)
            if (
                name[0] in _KOREAN_SURNAMES
                and name not in _KOREAN_PERSON_COMMON_WORDS
                and not _PERSON_LABEL_WORD_RE.fullmatch(name)
                and (len(name) == 5 or _is_plausible_korean_person_surface(name))
            ):
                spans.append(_span(text, match, 1, Category.PERSON, 0.9, Source.STRUCTURE))
        for match in _COURT_CASE_RE.finditer(text):
            spans.append(_span(text, match, 1, Category.ID, 0.95, Source.REGEX))
        for match in _VEHICLE_PLATE_RE.finditer(text):
            if re.search(r"\d([가-힣])", match.group(1)).group(1) in _PLATE_SYLLABLES:
                spans.append(_span(text, match, 1, Category.ID, 0.85, Source.REGEX))
        for match in _HEALTH_INSURANCE_RE.finditer(text):
            spans.append(_span(text, match, 1, Category.GOV_ID, 0.9, Source.REGEX))
        for match in _MESSENGER_ID_RE.finditer(text):
            spans.append(_span(text, match, 1, Category.ID, 0.9, Source.REGEX))
        for match in _BARE_DRIVER_ID_RE.finditer(text):
            if checksums.korean_driver_license_ok(match.group(1)):
                spans.append(
                    _span(text, match, 1, Category.GOV_ID, 0.92, Source.REGEX)
                )

        for match in _PASSPORT_RE.finditer(text):
            if checksums.korean_passport_ok(match.group(1)):
                spans.append(
                    _span(text, match, 1, Category.GOV_ID, 0.99, Source.REGEX)
                )
        for match in _BARE_PASSPORT_RE.finditer(text):
            if checksums.korean_passport_ok(match.group(1)):
                spans.append(
                    _span(text, match, 1, Category.GOV_ID, 0.9, Source.REGEX)
                )

        for match in _LABELED_BANK_ACCOUNT_RE.finditer(text):
            digits = re.sub(r"\D", "", match.group(1))
            after_bank = re.search(r"(?:은행|뱅크|금고|농협|신협)\s*$", text[:match.start(1)])
            if (10 <= len(digits) <= 14 and (not digits.startswith("0") or after_bank)
                    or after_bank and 8 <= len(digits) < 10 and "-" in match.group(1)):
                spans.append(
                    _span(text, match, 1, Category.BANK, 0.95, Source.REGEX)
                )
        for match in _BARE_BANK_ACCOUNT_RE.finditer(text):
            spans.append(
                _span(text, match, 1, Category.BANK, 0.9, Source.REGEX)
            )

        for pattern, category, confidence in (
            (_ADDRESS_RE, Category.ADDRESS, 0.95),
            (_STREET_ADDRESS_RE, Category.ADDRESS, 0.95),
        ):
            for match in pattern.finditer(text):
                spans.append(
                    _span(text, match, 1, category, confidence, Source.REGEX)
                )

        from redactor.detection.korean_addressed import addressed
        from redactor.detection.korean_places import places

        spans.extend(_spoken_cues(text))
        spans.extend(addressed(text))
        spans.extend(places(text))

        unique: dict[tuple[int, int, Category], TextSpan] = {}
        for span in spans:
            unique.setdefault((span.start, span.end, span.category), span)
        remapped = remap_spans(
            sorted(unique.values(), key=lambda span: (span.start, span.end)),
            offset_map,
            source,
        )
        # NFKC folds ㈜ to "(" and the detector keeps only that first character,
        # so the circled form has to be read on the original string.
        seen = {(span.start, span.end, span.category) for span in remapped}
        for match in _LEGAL_ORG_ABBREV_RE.finditer(source):
            if "㈜" not in match.group(1):
                continue
            short_raw = match.group(2)
            if not _is_plausible_suffix_org_name(short_raw):
                continue
            full = _emit_surface(
                source, *match.span(1), Category.ORG, 0.98, Source.STRUCTURE
            )
            if full is None:
                continue
            key = (full.start, full.end, full.category)
            if key not in seen:
                remapped.append(full)
                seen.add(key)
        return sorted(remapped, key=lambda span: (span.start, span.end))
