"""A date beside a word for birth, however the date is written: "DOB 7 Feb 1984", "19840207생", "S59.2.7生", "07.02.84 г.р."."""

from __future__ import annotations

import re

from redactor.models import Category, Source, TextSpan

_D, _M = r"(?:0?[1-9]|[12]\d|3[01])", r"(?:0?[1-9]|1[0-2])"
_Y = r"(?:19|20)\d{2}"
_YY = r"(?:19|20)?\d{2}"
_MONTH = (r"(?i:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?")
_MONTH_RU = r"(?i:янв|фев|мар|апр|ма[йя]|июн|июл|авг|сен|окт|ноя|дек)[а-я]{0,6}\.?"
_NUMERIC = (rf"(?:'?{_YY}[ ]?[./-][ ]?{_M}[ ]?[./-][ ]?{_D}\.?|{_D}[ ]?[./-][ ]?{_M}[ ]?[./-][ ]?'?{_YY}|{_M}[./-]{_D}[./-]{_YY}|{_D}[ ]{_M}[ ]{_Y}"
            rf"|{_Y}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])|\d{{2}}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01]))")
_KANJI = "〇一二三四五六七八九十元"
_DATE = (rf"(?:{_D}(?:st|nd|rd|th)?(?:[ ]of)?[ -]?{_MONTH}[ ,-]{{0,2}}'?{_YY}|{_MONTH}[ -]?{_D}(?:st|nd|rd|th)?[ ,-]{{1,2}}'?{_YY}"
         rf"|{_D}[ ]{_MONTH_RU}[ ]{_YY}(?:[ ]?(?:года|г\.))?"
         rf"|{_YY}[ ]?년[ ]?{_M}[ ]?월[ ]?{_D}[ ]?일"
         rf"|(?:昭和|平成|令和|大正|明治|[SHRTM])?[ ]?(?:\d{{1,4}}|[{_KANJI}]{{1,4}})[ ]?年[ ]?(?:\d{{1,2}}|[{_KANJI}]{{1,3}})[ ]?月[ ]?(?:\d{{1,2}}|[{_KANJI}]{{1,3}})[ ]?日"
         rf"|[SHRTM]\d{{1,2}}[./-]{_M}[./-]{_D}"
         rf"|{_NUMERIC})")
_GAP = r"[ \t　]*[:：=()（–—-]{0,2}[ \t　]*"
_NOT_IN_A_NUMBER = r"(?<![\d./-])"
_ENDS = r"(?![\d/-]|\.\d)"
_BEFORE = (r"(?:(?<![A-Za-z])(?:(?i:d\.?[ ]?o\.?[ ]?b\.?|date[ ]of[ ]birth|birth[ -]?date|birthday|born)(?i:[ ](?:on|is|was))?|(?<![A-Za-z.] )(?<![A-Za-z.])b\.|(?<=[a-z]{3} \()b\.|(?<=, )b\.)"
           r"|(?:생년월일|출생(?:연월일|일자?)?|생일|태어난[ ]?날)(?:은|이|는)?"
           r"|(?:生年月日|誕生日|出生日|出生年月日)(?:は|が)?"
           r"|(?<![А-Яа-яЁё])(?i:дат[аыеу][ ]рожд(?:ения|\.)|день[ ]рождения|родил(?:ся|ась)|рожд[её]н(?:а|ный|ная)?|д\.[ ]?р\.|др(?=[ ]?:)))")
_AFTER = r"(?=[ 　]?(?:년?생(?:(?![가-힣])|(?=이[고며라에었]|입니|인[ 데]|으로|의[ ]|남|여자))|출생(?![률아신])|태어|生(?:まれ)?(?![一-龯])|(?i:г\.?[ ]?р\.|года[ ]рождения)|[ ]?[(（–—-]{1,2}[ ]?(?i:d\.?o\.?b|birthday|date of birth|생년월일|生年月日|дата рождения)))"

_RULES = (re.compile(rf"{_BEFORE}{_GAP}{_NOT_IN_A_NUMBER}({_DATE}){_ENDS}"),
          re.compile(rf"{_NOT_IN_A_NUMBER}(?<![A-Za-z])({_DATE}){_AFTER}"),
          # "Зайцев Иван Иванович, 14.06.1983."
          re.compile(rf"(?:[ое]вич|[ое]вн|ичн|ьич)[а-я]{{0,2}},?[ ]\(?({_D}\.{_M}\.(?:19[2-9]\d|200\d|201\d)){_ENDS}"))


class BirthdayDetector:
    name = "birthdays"

    def detect(self, text: str) -> list[TextSpan]:
        found = {m.span(1) for rule in _RULES for m in rule.finditer(text)}
        # The same date elsewhere is still the birthday ("паспорт …, дата 07.02.1984").
        for a, b in list(found):
            value = text[a:b]
            if sum(c.isdigit() for c in value) >= 6:
                found |= {m.span() for m in re.finditer(rf"(?<![\w./-]){re.escape(value)}(?![\d/-]|\.\d)", text)}
        return [TextSpan(start=a, end=b, text=text[a:b], category=Category.DATE, confidence=0.88, sources=[Source.STRUCTURE], subtype="birthday") for a, b in sorted(found)]
