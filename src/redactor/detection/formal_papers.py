"""Obituaries, tickets, laboratory slips, official Korean letters, parish and army papers."""

from __future__ import annotations

import re

from redactor.detection.case_papers import _SHORT_FORMS
from redactor.detection.first_names import _ALSO_SOMETHING_ELSE
from redactor.detection.japanese_names import _FAMILY, _STARTS
from redactor.detection.korean_names import NAME_ENDING
from redactor.detection.korean_vocab import is_word
from redactor.detection.latin_names import _known
from redactor.detection.quick_notes import _SURNAMES_KO
from redactor.models import Category, Source, TextSpan

_MONTHS = "(?:JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)"
_KIN_OF = re.compile(
    r"(?<![A-Za-z])(?i:mum|mother|mam|father|dad|husband|wife|widow|widower|son|daughter|brother|sister|grand(?:mother|father|ma|pa|son|daughter)|nan|gran|partner|aunt|uncle|stepfather|stepmother)[ ](?:to|of)[ ](?:the late[ ])?"
    r"([A-Z][a-z]{2,14}(?:(?:,[ ]|,?[ ]and[ ])[A-Z][a-z]{2,14}){0,8})(?![a-z])")
_BESIDE_A_PHONE = re.compile(r"(?<![A-Za-z.])([A-Z][a-z]{2,14})(?=[ ]\((?:\+|0)\d[\d ]{8,14}\))")
_NAME_KO = rf"[{_SURNAMES_KO}][가-힣]{{2}}"
_PEOPLE_KO: tuple[re.Pattern[str], ...] = (
    # "총무과장 산창환"
    re.compile(rf"(?<![가-힣])[가-힣]{{0,6}}(?:과장|부장|팀장|실장|국장|계장|주무관|사무관|서기관|소장|원장|대장|반장|처장|단장|지점장|센터장|면장|동장|읍장|이장|통장)[ ]({_NAME_KO})(?=(?:님)?{NAME_ENDING}?(?![가-힣]))"),
    # "편가온 집사", "표아린 성도 가정"
    re.compile(rf"(?<![가-힣])({_NAME_KO})(?=[ ]?(?:집사|권사|장로|성도|전도사|목사|사모|형제|자매|스님|수녀|법사|교무|구역장|순장|간사|속장)(?:님)?(?:은|는|이|가|을|를|의|과|와|께|께서|님)?(?![가-힣]))"),
    re.compile(rf"(?<![가-힣])(?:이병|일병|상병|병장|하사|중사|상사|원사|준위|소위|중위|대위|소령|중령|대령|순경|경장|경사|경위|경감|경정|총경|소방사|소방교|소방장)[ ]({_NAME_KO})(?=(?:님)?{NAME_ENDING}?(?![가-힣]))"),
)
# A name cut by the end of a line after its role: "証人 東雲\n澄江 が署名"
_CUT_JA = re.compile(rf"(?:証人|立会人|保証人|担当者?|署名人|申請者|契約者|被害者|目撃者|通報者|届出人|受取人|患者)[ 　:：]+({_STARTS}(?:{_FAMILY})\n[一-龯々]{{1,3}})(?=[ 　]?(?:が|は|を|に|の|と|様|さん|氏|殿|も))")
_DECEASED_JA = re.compile(rf"(?:故|亡)[ 　]?({_STARTS}(?:{_FAMILY})[ 　]?[一-龯々ぁ-ん]{{1,3}}?)(?=儀|様|氏|殿|の|[ 　\n（(、。]|$)")
_PERSON_IN_A_ROW = re.compile(r"\|[ ]*([A-Z][A-Za-z'’-]+,?[ ][A-Z]{1,2})[ ]*\|[ ]*(?:M|F|Male|Female)[ ]*\|[ ]*(\d{1,2}[./-]\d{1,2}[./-]\d{2,4})(?![\d./-])")
# Relatives and parties in running text: "장남 편도식에게", "母・美和子より", "her ex, Percy, ..."
_KIN_KO = re.compile(rf"(?<![가-힣])(?:장남|차남|삼남|장녀|차녀|삼녀|배우자|남편|아내|부친|모친|조부|조모|사위|며느리|손자|손녀|남동생|여동생)[ ]({_NAME_KO})(?=(?:님|씨)?(?:에게|에게서|한테|께|께서|은|는|이|가|을|를|의|과|와|도|,|\.|\)|$)(?![가-힣]))")
_KIN_JA = re.compile(r"(?:父|母|夫|妻|長男|長女|次男|次女|兄|弟|姉|妹|祖父|祖母|孫|息子|娘)・([一-龯々]{1,3}?)(?=(?:さん|様|氏|ちゃん|くん|君)?(?:より|から|が|は|に|を|の|と|も|へ|[（(]\d{1,3}(?:歳)?[)）]))")
_NOT_JA = frozenset("父 母 夫 妻 兄 弟 姉 妹 子 孫 祖父 祖母 親 親族 家族 友人 知人 本人 保護者 義父 義母 叔父 叔母 兄弟 姉妹 長男 長女 次男 次女 息子 娘 子供 同居人 親戚 後見人 両親 夫婦 配偶者 内縁 恋人 教師 担任".split())
_KIN_WORDS = r"(?:ex|ex-husband|ex-wife|mum|mom|dad|mother|father|husband|wife|partner|girlfriend|boyfriend|son|daughter|brother|sister|nan|gran|granny|grandad|grandpa|grandma|auntie|aunt|uncle|cousin|niece|nephew|stepdad|stepmum|carer|fianc[ée]e?)"
_KIN_ALOUD = re.compile(rf"(?<![A-Za-z])(?i:my|her|his|their|our|your)[ ](?:late[ ]|older[ ]|younger[ ]|eldest[ ]|youngest[ ]|little[ ]|big[ ])?{_KIN_WORDS},[ ]([A-Z][a-z]{{2,14}})(?=,|\.|[ ]\()")
_KIN_SHORT = re.compile(rf"(?<![A-Za-z]){_KIN_WORDS}[ ]([A-Z][a-z]{{1,14}})(?![A-Za-z'’-]|[ ][A-Z][a-z])")
_ROLE_EN = re.compile(r"(?<![A-Za-z])(?:driver|passenger|pedestrian|cyclist|witness|claimant|defendant|tenant|landlord|landlady|patient|victim|suspect|complainant|neighbour|carer|lodger|applicant|appellant|respondent|executor|beneficiary|insured|policyholder)[ ]"
                      r"((?:(?:Mr|Mrs|Ms|Miss|Dr)\.?[ ])?[A-Z][a-z]{2,14}[ ][A-Z][a-z]{2,14}(?:-[A-Z][a-z]+)?)(?![A-Za-z])")
# "Rahul, pls check", "thanks Rahul"
_SPOKEN_TO = re.compile(r"(?m)(?:^|(?<=[.!?][ ])|(?<=[>\]:-][ ]))(?:@|(?i:hi|hey|hello|morning|ok|okay)[ ,]{1,2})?([A-Z][a-z]{2,14})(?=[ ]?(?:,|-|–)?[ ](?:pls|plz|please|can|could|would|will|did|do|have|are)(?:[ ](?:you|u|check|send|call|confirm|look|see|update|ring|chase|book|take|make|let|bring|forward|sort|ask|get)\b))")
_THANKED = re.compile(r"(?<![A-Za-z])(?i:thanks|thank you|thx|cheers|ta|sorry|welcome|congrats)(?:,|[ ]so much|[ ]again)?[ ]([A-Z][a-z]{2,14})(?=[ ]?(?:[.,!\n]|$))")
_NOT_EN = frozenset("the and but who january february march april may june july august september october november december monday tuesday wednesday thursday friday saturday sunday christmas easter north south east west street road centre center "
                    "services service care support portal journey information experience safety details number name form statement guide policy act code records record rights association union board england scotland wales ireland london british english".split())
_FIRST_AND_LETTER = re.compile(r"(?<![A-Za-z.])([A-Z][a-z]{2,14}[ ][A-Z])(?=[ ]\([a-z]|,[ ][A-Z][a-z]+[ ][A-Z]\b|[ ]-[ ][a-z])")
_NUMBERS: tuple[tuple[re.Pattern[str], Category], ...] = (
    (re.compile(r"(?<![A-Za-z])(?:PP|PPT|(?i:passport))(?:[ ](?i:no\.?|number))?[ ]?[:#]?[ ]?((?=[A-Z0-9]*\d{5})[A-Z0-9]{8,9})(?![A-Za-z0-9])"), Category.GOV_ID),
    (re.compile(rf"(?<![A-Za-z])(?:PP|PPT|DOB|PASSPORT)\b[^\n]{{0,60}}?(?<![A-Z0-9])(\d{{2}}{_MONTHS}(?:19|20)?\d{{2}})(?![A-Z0-9])"), Category.DATE),
    (re.compile(r"(?i:(?<![a-z])(?:e-?tkt|e-?ticket|ticket|tkt)(?:[ ](?:no\.?|number))?)[ ]?[:#]?[ ]?(\d{3}[- ]?\d{10})(?!\d)"), Category.ID),
    (re.compile(r"(?i:(?<![a-z])(?:specimen|sample|accession|lab|barcode)(?:[ ](?:no\.?|number|id|ref))?)[ ]?[:#][ ]?((?!(?:19|20)\d\d(?![\w-]))(?=[A-Z0-9-]*\d{4})[A-Z0-9]{1,6}(?:-[A-Z0-9]{2,10}){0,2})(?![A-Za-z0-9-])"), Category.ID),
    (re.compile(r"(?:접수|민원|신청|문서|허가|처리|신고|발급|확인|증명서?)[ ]?번호[ \t:：]*((?=[0-9A-Z-]*\d{4})[0-9A-Z]{1,5}(?:-[0-9A-Z]{2,8}){1,4})(?![0-9A-Za-z-])"), Category.ID),
    (re.compile(r"(?<!\d)(050[2-8][- ]?\d{3,4}[- ]?\d{4})(?!\d)"), Category.PHONE),
    (re.compile(r"(?:공동[ ]?현관|현관|출입문|도어락)[ ]?(?:비밀번호|비번|번호)?[ :：]*([#*][ ]?\d{3,8}[#*]{0,2})(?!\d)"), Category.ID),
    (re.compile(r"(?i:(?<![a-z])(?:insurer|insurers|solicitors?|claim|claims|our|your|their|policy|case|file)(?:'s|')?[ \n]ref(?:erence)?)[ ]?[:.#]?[ \n]?((?=[A-Z0-9/-]*\d{3})[A-Z0-9]{2,10}(?:[/-][A-Z0-9]{1,10}){0,3})(?![A-Za-z0-9/-])"), Category.ID),
    (re.compile(r"(?:군번[ \t:：]*|(?:이병|일병|상병|병장|하사|중사|상사|원사|준위|소위|중위|대위|소령|중령|대령)[ ][가-힣]{2,4}[ ]?\()(\d{2}-\d{5,8})(?!\d)"), Category.GOV_ID),
    (re.compile(r"(?i:(?<![a-z])(?:insta(?:gram)?|ig|twitter|tiktok|snap(?:chat)?|threads|tinder|discord))[ ]?(?:[:@(]|is[ ])[ @:]{0,2}((?=[a-z.]*[\d_]|[a-z]+\.[a-z])[a-z0-9_][a-z0-9_.]{2,28}[a-z0-9_])(?![\w/])"), Category.ID),
    (re.compile(r"(?i:(?<![a-z])(?:follow|dm|add|message|tag|find me|i'm))[ ](?:me[ ])?(?:at[ ]|on[ ])?@((?=[a-z.]*[\d_])[a-z][a-z0-9_.]{3,29})(?![\w/])"), Category.ID),
)
_NOT_A_NAME_KO = re.compile(r"(?:회의|보고|결재|승인|협의|전결|대결|주재|공석|임명|채용|이하|이상|주관|지시|명의|선임|위촉|면담|인사|교체|고시|공고|안내|문의|연락|우리|이번|지난|기도|심방|전도|선교|성경|주일|모임|전체|여러|모든|새신|남녀|청년|원로|안수|시무|서리|명예|은퇴).*")


def _is_first_name(word: str) -> bool:
    return (word.lower() in _known() or word in _SHORT_FORMS) and word.lower() not in _ALSO_SOMETHING_ELSE


class FormalPaperDetector:
    name = "formal_papers"

    def detect(self, text: str) -> list[TextSpan]:
        found: set[tuple[int, int, Category]] = {(*m.span(1), category) for rule, category in _NUMBERS for m in rule.finditer(text)}
        for m in _KIN_OF.finditer(text):
            words = [w for w in re.finditer(r"[A-Z][a-z]+", m.group(1))]
            if any(_is_first_name(w.group()) for w in words):
                found |= {(m.start(1) + w.start(), m.start(1) + w.end(), Category.PERSON) for w in words}
        found |= {(*m.span(1), Category.PERSON) for m in _BESIDE_A_PHONE.finditer(text) if _is_first_name(m.group(1))}
        for rule in _PEOPLE_KO:
            found |= {(*m.span(1), Category.PERSON) for m in rule.finditer(text) if not is_word(m.group(1)) and not _NOT_A_NAME_KO.fullmatch(m.group(1))}
        found |= {(*m.span(1), Category.PERSON) for rule in (_DECEASED_JA, _CUT_JA) for m in rule.finditer(text)}
        found |= {(*m.span(1), Category.PERSON) for m in _KIN_KO.finditer(text) if not is_word(m.group(1)) and not _NOT_A_NAME_KO.fullmatch(m.group(1))}
        found |= {(*m.span(1), Category.PERSON) for m in _KIN_JA.finditer(text) if m.group(1) not in _NOT_JA}
        found |= {(*m.span(1), Category.PERSON) for m in _KIN_ALOUD.finditer(text) if m.group(1).lower() not in _NOT_EN}
        found |= {(*m.span(1), Category.PERSON) for rule in (_KIN_SHORT, _FIRST_AND_LETTER, _SPOKEN_TO, _THANKED) for m in rule.finditer(text) if _is_first_name(m.group(1).split()[0])}
        found |= {(*m.span(1), Category.PERSON) for m in _ROLE_EN.finditer(text) if not _NOT_EN & set(m.group(1).lower().split())}
        for m in _PERSON_IN_A_ROW.finditer(text):
            found |= {(*m.span(1), Category.PERSON), (*m.span(2), Category.DATE)}
        return [TextSpan(start=a, end=b, text=text[a:b], category=c, confidence=0.84, sources=[Source.STRUCTURE], subtype="name_list" if c is Category.PERSON else None)
                for a, b, c in sorted(found, key=lambda f: f[:2])]
