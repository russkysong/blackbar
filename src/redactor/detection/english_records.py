"""People and numbers as English forms, medical notes and tickets write them.

"OKONKWO, Imogen", "Dr T. Marchetti", "QUIGLEY/SAOIRSE MS", "MRN 00482913".
"""

from __future__ import annotations

import re

from redactor.models import Category, Source, TextSpan

_NOT_A_SPEAKER = frozenset(
    "monday tuesday wednesday thursday friday saturday sunday january february march april may june july august september october november december "
    "the this that these those there then they when what where while section article clause schedule exhibit agreement party parties company buyer seller "
    "tenant landlord lender borrower licensee licensor client customer supplier contractor employee employer plaintiff defendant claimant respondent court "
    "judge counsel lawyer police officials yes not none nothing here premises amount notice property goods services products shares notes loan land".split())
_SURNAME = r"[A-Z][a-zà-ÿ]+(?:['’-][A-Z]?[a-zà-ÿ]+)*"
_CAPS = r"[A-Z]{2,}(?:['’ -][A-Z]{2,}){0,2}"
_NUMBER = r"(?:[ \t]*(?:no\.?|number|num\.?|ID|#|ref(?:erence)?\.?))"
_IS = r"[ \t]*(?:[:#]|is|-)?[ \t]*"
_CODE = r"((?=[A-Z0-9/-]*\d[A-Z0-9/-]*\d[A-Z0-9/-]*\d)[A-Z0-9](?:[A-Z0-9/-]{2,18})[A-Z0-9])(?![A-Za-z0-9])"

_ID_RULES: tuple[tuple[re.Pattern[str], Category], ...] = (
    (re.compile(rf"\b(?:MRN|(?i:medical[ \t]+record){_NUMBER}|(?i:hospital|patient){_NUMBER}){_IS}{_CODE}"), Category.ID),
    (re.compile(rf"\b(?i:employee|staff|payroll|personnel|student|pupil|membership|badge|inmate|prisoner|claim|crime|booking|passenger){_NUMBER}{_IS}{_CODE}"), Category.ID),
    (re.compile(r"\b(?i:booking|reservation|confirmation)[ \t]+(?i:ref(?:erence)?\.?|code|number|no\.?)[ \t]*[:#]?[ \t]*((?=[A-Z]*\d)(?=\d*[A-Z])[A-Z0-9]{6})(?![A-Za-z0-9])"), Category.ID),
    (re.compile(rf"\b(?:UTR|(?i:unique[ \t]+taxpayer[ \t]+reference))(?:[ \t]*(?i:no\.?|number))?{_IS}(\d{{5}}[ ]?\d{{5}})(?!\d)"), Category.GOV_ID),
    (re.compile(rf"\b(?i:driv(?:ing|er)(?:['’]?s)?[ \t]+licen[cs]e)(?:[ \t]*(?i:no\.?|number))?{_IS}([A-Z9]{{5}}\d{{6}}[A-Z9]{{2}}[A-Z0-9]{{3}})(?![A-Za-z0-9])"), Category.GOV_ID),
    (re.compile(rf"\b(?i:a/c|acct\.?)(?:[ \t]*(?i:no\.?|number))?{_IS}(\d{{6,12}})(?![\d-])"), Category.BANK),
    (re.compile(r"\b(?i:record|case|ticket|(?:repair|work|job|sales|purchase)[ \t]+order|customer|client|account|file)(?:[ \t]*(?i:no\.?|number|ref\.?|id))?[ \t]*[-–:]?[ \t]*#?[ \t]*(\d{6,12})(?![\d-]|[.,]\d)"), Category.ID),
    # A UK mobile or area code: five digits, a space, six more.
    (re.compile(r"(?<![\d+-])(0(?:7\d{3}|1\d{3})[ ](?:\d{6}|\d{3}[ ]\d{3}))(?![\d-]|[ ]\d)"), Category.PHONE),
    (re.compile(r"(?i)(?<![\w.])([a-z0-9][a-z0-9._+-]{1,40}[ ]?[\[({][ ]?at[ ]?[\])}][ ]?[a-z0-9-]{2,40}(?:[ ]?(?:[\[({][ ]?dot[ ]?[\])}]|\.)[ ]?[a-z0-9-]{2,20}){1,3})"), Category.EMAIL),
)
_TITLED_INITIAL = re.compile(rf"\b(?:Dr|Mr|Mrs|Ms|Miss|Prof|Professor|Sister|Nurse|Sgt|Cllr|Rev)\.?[ \t]+((?:[A-Z]\.?[ ]?){{1,3}}{_SURNAME})")
_CAPS_FIRST = re.compile(rf"(?<![A-Za-z])({_CAPS}),[ ]([A-Z][a-zà-ÿ]+(?:-[A-Z][a-z]+)?)(?![a-z])")
_ABOUT_A_PATIENT = re.compile(r"[ \t]*(?:\((?:[MF]|male|female|age|\d{1,3})\b|,?[ \t]*(?:MRN|DOB|D\.O\.B|born|aged?)\b)", re.I)
_LABELLED = re.compile(r"(?:\b(?:Pt|Patient|Name|Client|Tenant|Passenger|Employee|Pupil|Student|Claimant|Insured|Surname)[ \t]*[:.][ \t]*)$", re.I)
_TICKET = re.compile(r"(?<![A-Za-z/])((?!AND/|OR/|N/A)[A-Z]{2,}(?:-[A-Z]{2,})?/(?!OR\b|AND\b)[A-Z]{2,}(?:[ ][A-Z]{2,})?)[ ]?(?=(?:MR|MRS|MS|MISS|MSTR|DR)\b)")
_SAID = re.compile(rf"[\"”’,][ \t]+(?:said|replied|asked|added|recalled|testified|explained|insisted)[ \t]+({_SURNAME}(?:[ \t]+{_SURNAME})?)(?=[.,;:]|[ \t]*\n|$)")

# Only people do these, so an unfamiliar first name is safe to take: "Oluwaseun was admitted".
_DID = re.compile(
    rf"(?<![A-Za-z0-9'’.-])({_SURNAME}(?:[ ]{_SURNAME})?)[ ](?:(?:was|had[ ]been|is[ ]being|were)[ ](?:admitted|discharged|diagnosed|hospitali[sz]ed|arrested|born|bullied|widowed|pregnant|"
    r"tearful|unconscious|breathless|on[ ](?:maternity|paternity|sick|annual)[ ]leave|off[ ]sick)|(?:has[ ]|had[ ])?(?:resigned|phoned|vomited|fainted|nodded|shrugged|smiled|whispered))\b")
_NOT_A_DOER = frozenset(
    "patient nobody somebody someone everyone everybody anyone he she it we you who one both others neither either children mother father brother sister mum dad son daughter "
    "evidence data nurse doctor staff management yesterday today later then also once he's baby husband wife victim suspect witness student teacher driver manager director chairman president minister".split())


class EnglishRecordDetector:
    name = "english_records"

    def detect(self, text: str) -> list[TextSpan]:
        from redactor.detection.patterns import _GIVEN_NAMES, _NAME_STOPWORDS, _ORG_SUFFIX_WORDS

        out = [self._span(text, *m.span(1), category) for pattern, category in _ID_RULES for m in pattern.finditer(text)]
        people = [m.span(1) for m in _TITLED_INITIAL.finditer(text)] + [m.span(1) for m in _TICKET.finditer(text)]
        for m in _CAPS_FIRST.finditer(text):
            surname = {w.lower() for w in re.split(r"[ '’-]", m.group(1))}
            if surname & (_NAME_STOPWORDS | _ORG_SUFFIX_WORDS) or m.group(2).lower() in _NOT_A_SPEAKER | _NAME_STOPWORDS:
                continue
            if m.group(2).split("-")[0].lower() in _GIVEN_NAMES or _ABOUT_A_PATIENT.match(text, m.end()) or _LABELLED.search(text[max(0, m.start() - 16):m.start()]):
                people.append(m.span())
        for m in _SAID.finditer(text):
            words = {w.lower() for w in m.group(1).split()}
            if not words & (_NOT_A_SPEAKER | _NAME_STOPWORDS | _ORG_SUFFIX_WORDS):
                people.append(m.span(1))
        for m in _DID.finditer(text):
            start, words = m.start(1), m.group(1).split()
            if len(words) == 2 and words[0].lower() in _NOT_A_DOER | _NOT_A_SPEAKER | _NAME_STOPWORDS:
                start += len(words.pop(0)) + 1
            if not {w.lower() for w in words} & (_NOT_A_DOER | _NOT_A_SPEAKER | _NAME_STOPWORDS | _ORG_SUFFIX_WORDS):
                people.append((start, m.end(1)))
        return out + [self._span(text, a, b, Category.PERSON) for a, b in people]

    @staticmethod
    def _span(text: str, start: int, end: int, category: Category) -> TextSpan:
        return TextSpan(start=start, end=end, text=text[start:end], category=category, confidence=0.9, sources=[Source.STRUCTURE])
