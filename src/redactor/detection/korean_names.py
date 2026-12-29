"""Compact Hangul↔Hanja / romanization helpers for Korean person linking.

Surname and given-name maps follow the ko-pii MIT-licensed hanja map
(Revised Romanization syllable decomposition); no runtime dependency on the
source list. The surname map is extended to the full top-100 2015 Statistics
Korea census set (including homophone Hanja variants — 정/丁, 유/劉, 유/兪,
신/辛, 신/愼, 전/田, 임/任, 장/蔣, 강/康, 노/魯, 주/周, 방/房, 여/呂, 여/余,
진/陳, 진/秦, 변/卞, 변/邊, 양/梁, 양/楊, 성/成), which is our own coverage
call: ko-pii ships the top-45. Given-name chars are a trimmed subset of the
ko-pii list plus a few added characters (順, 子, 姬, 祥, 良) for name-linking
recall. ``NOTICE`` carries the ko-pii MIT attribution.
"""

from __future__ import annotations

import re

_SURNAME_HANJA: dict[str, str] = {
    # Top-45 from the ko-pii MIT hanja map (verbatim).
    "金": "김", "李": "이", "朴": "박", "崔": "최", "鄭": "정",
    "姜": "강", "趙": "조", "尹": "윤", "張": "장", "林": "임",
    "韓": "한", "吳": "오", "徐": "서", "申": "신", "權": "권",
    "黃": "황", "安": "안", "宋": "송", "全": "전", "洪": "홍",
    "柳": "유", "高": "고", "文": "문", "梁": "양", "孫": "손",
    "裵": "배", "白": "백", "許": "허", "南": "남", "沈": "심",
    "盧": "노", "河": "하", "郭": "곽", "成": "성", "車": "차",
    "朱": "주", "禹": "우", "具": "구", "閔": "민",
    # Ranks 46-100 of the 2015 Statistics Korea census, plus homophone
    # Hanja variants (same Hangul surname, different Hanja — e.g. 정/丁,
    # 유/劉, 유/兪, 신/辛, 신/愼, 전/田, 임/任, 장/蔣, 강/康, 노/魯, 주/周,
    # 방/房, 여/呂, 여/余, 진/陳, 진/秦, 변/卞, 변/邊, 양/楊).
    "兪": "유", "劉": "유", "丁": "정", "任": "임", "田": "전", "辛": "신",
    "愼": "신", "羅": "나", "陳": "진", "秦": "진", "池": "지", "嚴": "엄",
    "蔡": "채", "元": "원", "千": "천", "方": "방", "房": "방", "孔": "공",
    "康": "강", "玄": "현", "咸": "함", "卞": "변", "邊": "변", "廉": "염",
    "楊": "양", "呂": "여", "余": "여", "秋": "추", "魯": "노", "都": "도",
    "蘇": "소", "石": "석", "宣": "선", "薛": "설", "馬": "마", "吉": "길",
    "周": "주", "延": "연", "魏": "위", "表": "표", "明": "명", "奇": "기",
    "潘": "반", "王": "왕", "琴": "금", "玉": "옥", "陸": "육", "印": "인",
    "孟": "맹", "諸": "제", "牟": "모", "蔣": "장", "卓": "탁", "鞠": "국",
    "魚": "어", "殷": "은", "片": "편",
    # Compound surnames.
    "南宮": "남궁", "皇甫": "황보", "諸葛": "제갈", "司空": "사공",
    "鮮于": "선우", "獨孤": "독고",
}

_GIVEN_HANJA: dict[str, str] = {
    "吉": "길", "童": "동", "民": "민", "秀": "수", "賢": "현",
    "俊": "준", "京": "경", "美": "미", "英": "영", "正": "정",
    "雅": "아", "智": "지", "誠": "성", "雄": "웅", "勇": "용",
    "敏": "민", "貞": "정", "宇": "우", "祥": "상", "煥": "환",
    "勳": "훈", "錫": "석", "彬": "빈", "東": "동", "守": "수",
    "炯": "형", "辰": "진", "鎭": "진", "完": "완", "瑛": "영",
    "燦": "찬", "亨": "형", "在": "재", "宰": "재", "靜": "정",
    "希": "희", "玟": "민", "彩": "채", "顯": "현", "玄": "현",
    "豪": "호", "皓": "호", "昊": "호", "浩": "호", "和": "화",
    "華": "화", "永": "영", "榮": "영", "眞": "진", "敬": "경",
    "慶": "경", "晶": "정", "順": "순", "子": "자", "姬": "희",
    # Extra given-name chars from the ko-pii MIT hanja source.
    "鎬": "호", "杰": "걸", "燁": "엽", "翰": "한", "馨": "형",
    "弘": "홍", "兒": "아", "采": "채", "好": "호", "縞": "호",
    "梨": "리", "里": "리", "理": "리", "莉": "리", "蘭": "란",
    "用": "용", "瑢": "용", "鎔": "용", "溶": "용", "瀅": "형",
    "晟": "성", "聖": "성", "婉": "완", "暎": "영", "津": "진",
    "炅": "경", "卿": "경", "靖": "정", "鼎": "정", "陳": "진",
    "煐": "영", "權": "권", "胡": "호", "梶": "미", "未": "미",
    "良": "량", "成": "성",
}

_COMPOUND_SURNAMES = frozenset({"남궁", "황보", "제갈", "사공", "선우", "독고"})

_INITIAL = [
    "g", "kk", "n", "d", "tt", "r", "m", "b", "pp", "s",
    "ss", "", "j", "jj", "ch", "k", "t", "p", "h",
]
_MEDIAL = [
    "a", "ae", "ya", "yae", "eo", "e", "yeo", "ye", "o", "wa",
    "wae", "oe", "yo", "u", "wo", "we", "wi", "yu", "eu", "ui", "i",
]
_FINAL = [
    "", "k", "kk", "ks", "n", "nj", "nh", "t", "l", "lk", "lm", "lp", "ls", "lt",
    "lp", "lh", "m", "p", "ps", "t", "tt", "ng", "j", "ch", "k", "t", "p", "h",
]

_HANGUL_HANJA_RE = re.compile(
    r"(?<![가-힣])([가-힣]{2,4})\s*[（(]\s*([\u4e00-\u9fff]{2,4})\s*[）)]"
)
_HANJA_NAME_RE = re.compile(r"(?<![\u4e00-\u9fff])([\u4e00-\u9fff]{2,4})(?![\u4e00-\u9fff])")


def hanja_to_hangul(text: str) -> str:
    """Best-effort Hanja→Hangul for Korean personal names."""
    if not text:
        return text
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        if i + 1 < n and text[i : i + 2] in _SURNAME_HANJA:
            out.append(_SURNAME_HANJA[text[i : i + 2]])
            i += 2
            continue
        ch = text[i]
        if ch in _SURNAME_HANJA:
            out.append(_SURNAME_HANJA[ch])
        elif ch in _GIVEN_HANJA:
            out.append(_GIVEN_HANJA[ch])
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def _romanize_syllable(ch: str) -> str:
    if not ("가" <= ch <= "힣"):
        return ch
    code = ord(ch) - 0xAC00
    initial_idx = code // (21 * 28)
    medial_idx = (code % (21 * 28)) // 28
    final_idx = code % 28
    return _INITIAL[initial_idx] + _MEDIAL[medial_idx] + _FINAL[final_idx]


def romanize_name(hangul: str) -> str:
    """``홍길동`` → ``Hong Gildong`` (surname + given, Revised Romanization)."""
    if not hangul:
        return hangul
    if len(hangul) >= 3 and hangul[:2] in _COMPOUND_SURNAMES:
        surname, given = hangul[:2], hangul[2:]
    else:
        surname, given = hangul[:1], hangul[1:]
    sur = "".join(_romanize_syllable(c) for c in surname)
    giv = "".join(_romanize_syllable(c) for c in given)
    return f"{sur[:1].upper() + sur[1:]} {giv[:1].upper() + giv[1:]}".strip()


def person_canonical_key(surface: str) -> str:
    """Normalize Hangul / Hanja / spaced romanization to one vault key token.

    Hangul and its Revised Romanization share a key so ``홍길동`` and
    ``Hong Gildong`` link as the same person.
    """
    value = surface.strip()
    if re.fullmatch(r"[\u4e00-\u9fff]{2,4}", value):
        value = hanja_to_hangul(value)
    if re.fullmatch(r"[가-힣]{2,4}", value):
        roman = re.sub(r"[\s\-]+", "", romanize_name(value)).casefold()
        return f"person:{roman}"
    collapsed = re.sub(r"[\s\-]+", "", value).casefold()
    return f"person:{collapsed}"


def _hanja_is_name(hanja: str) -> bool:
    if hanja[:2] in _SURNAME_HANJA:
        rest = hanja[2:]
    elif hanja[:1] in _SURNAME_HANJA:
        rest = hanja[1:]
    else:
        return False
    return bool(rest) and all(ch in _GIVEN_HANJA for ch in rest)


def iter_hangul_hanja_pairs(text: str):
    """Yield ``(hangul_span, hanja_span, hangul, hanja)`` for ``이름(漢字)``."""
    for match in _HANGUL_HANJA_RE.finditer(text):
        hangul, hanja = match.group(1), match.group(2)
        if not _hanja_is_name(hanja):
            continue
        yield match.span(1), match.span(2), hangul, hanja


def iter_standalone_hanja_names(text: str):
    """Yield ``(start, end, hangul)`` for bare Hanja personal names."""
    covered: list[tuple[int, int]] = []
    for _, hanja_span, _, _ in iter_hangul_hanja_pairs(text):
        covered.append(hanja_span)
    for match in _HANJA_NAME_RE.finditer(text):
        start, end = match.span(1)
        if any(a <= start and end <= b for a, b in covered):
            continue
        hanja = match.group(1)
        if not _hanja_is_name(hanja):
            continue
        hangul = hanja_to_hangul(hanja)
        if re.fullmatch(r"[가-힣]{2,4}", hangul):
            yield start, end, hangul


# Everything Korean writes straight onto a person's name: "김민준한테도", "김민준까지는", "김민준이라면".
_CASE = r"(?:에게서|에게|한테서|한테|께서|께|으로부터|로부터|에서|으로|까지|부터|조차|마저|처럼|보다|이랑|랑|하고|과|와|에|측|네|외|및|등)"
NAME_ENDING = (
    rf"(?:님|씨|군|양)?(?:이)?(?:{_CASE}?(?:은|는|도|만|이|가|을|를|의|요)?|"
    r"입니다|입니까|인데|인지|인가|일까|예요|에요|야|아|고|며|면|라면|라고|라는|라며|라도|라서|었다|였다|었고|였고|다|든지|든|나|면서|지만|네요|죠|지요|랍니다|란|자)(?![가-힣])")
