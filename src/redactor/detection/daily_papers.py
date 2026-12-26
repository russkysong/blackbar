"""Passport machine lines, parcels, door codes, payroll numbers, victims and pupils: details of everyday papers."""

from __future__ import annotations

import re

from redactor.detection.japanese_names import _FAMILY, _STARTS
from redactor.models import Category, Source, TextSpan

_RULES: tuple[tuple[re.Pattern[str], Category], ...] = (
    # Passport and ID card machine-readable lines.
    (re.compile(r"(?<![A-Z0-9<])([PIACV][A-Z<][A-Z<]{3}[A-Z]+(?:<[A-Z]+)*<<[A-Z<]{2,40})(?![A-Z0-9])"), Category.PERSON),
    (re.compile(r"(?<![A-Z0-9<])([A-Z0-9<]{9}\d[A-Z<]{3}\d{7}[MFX<]\d{7}[A-Z0-9<]{2,16})(?![A-Z0-9<])"), Category.GOV_ID),
    (re.compile(r"(?<![A-Z0-9<])(\d{7}[MFX<]\d{7}[A-Z<]{3}[A-Z0-9<]{12})(?![A-Z0-9<])"), Category.GOV_ID),
    # Parcels: the universal postal form, then labelled numbers.
    (re.compile(r"(?<![A-Za-z0-9])([A-Z]{2}[ ]?\d{3}[ ]?\d{3}[ ]?\d{3}[ ]?(?:AT|AU|BE|BR|CA|CH|CN|CZ|DE|DK|ES|FI|FR|GB|HK|HU|IE|IL|IN|IT|JP|KR|KZ|LT|LV|MX|MY|NL|NO|NZ|PL|PT|RO|RS|RU|SE|SG|TH|TR|TW|UA|US|UZ|VN|ZA))(?![A-Za-z0-9])"), Category.ID),
    (re.compile(r"(?i:(?<![a-z])(?:tracking|consignment|parcel|waybill|awb)(?:[ ](?:no\.?|number|id|code|ref))?|운송장(?:[ ]?번호)?|송장(?:[ ]?번호)?|등기(?:[ ]?번호)?|伝票番号|追跡番号|お問い?合わ?せ番号|送り状番号|трек(?:-?(?:номер|код))?|номер отправления|накладная)[ 　\t]*[:：#№]?[ 　\t]*((?=[A-Z0-9 -]*\d{3})[A-Z0-9]{2,6}(?:[ -]?[A-Z0-9]{2,6}){1,5})(?![A-Za-z0-9-])"), Category.ID),
    # Door and gate codes.
    (re.compile(r"(?:공동[ ]?현관|현관|출입문?|대문|도어락|경비실)[ ]?(?:비밀번호|비번|번호|코드)?[ \t]*[:：은는]?[ \t]*([#*]?\d{3,8}(?:[#*]\d{0,8}){0,3})(?![\d-]|[ ]?(?:원|호|층|명|시|분))"), Category.ID),
    (re.compile(r"(?i:(?<![a-z])(?:door|gate|entry|alarm|key ?safe|keypad|access|lock ?box)[ ](?:code|pin)(?:[ ]is)?|код (?:от )?(?:домофона|двери|подъезда|замка|сейфа)|домофон|オートロック(?:番号)?|暗証番号|入口番号)[ 　]*[:：—-]?[ 　]*([#*]?(?=[A-ZА-ЯЁ]*\d)[0-9A-ZА-ЯЁ]{3,8}[#*]?(?:\d{2,8}[#*]?)?)(?![\w-])"), Category.ID),
    # Keys and tokens of common services, and anything set as a secret in a settings file.
    (re.compile(r"(?<![A-Za-z0-9_-])((?:gh[pousr]_|github_pat_|glpat-|sk-(?=[A-Za-z0-9_-]*\d)(?=[A-Za-z0-9_-]*[A-Z])(?:ant-|proj-)?|sk_live_|sk_test_|rk_live_|xox[abprs]-|AKIA|ASIA|AIza|ya29\.|hf_|npm_|SG\.)[A-Za-z0-9_.-]{12,200}[A-Za-z0-9])"), Category.ID),
    (re.compile(r"(?i:(?<![a-z])[a-z0-9_.-]{0,40}(?:secret|passwd|password|api[_-]?key|access[_-]?key|auth[_-]?token|private[_-]?key|token)[a-z0-9_-]{0,20})[ \t]*[=:][ \t]*[\"']?((?=[A-Za-z0-9+/_.=-]*\d)(?=[A-Za-z0-9+/_.=-]*[A-Za-z])[A-Za-z0-9+/_=-]{16,200})(?![A-Za-z0-9+/(.])"), Category.ID),
    (re.compile(r"(?i:парол[ьяюе]м?)[ ]?(?:[:—=-]|от \S{2,20}[ ]?[:—-]?)?[ ]?[\"«']?((?=[^\s]*\d)(?=[^\s]*[A-Za-zА-Яа-я])[^\s\"»',;]{5,40})(?=[\s\"»',;.]|$)"), Category.ID),
    (re.compile(r"(?<![A-Za-z])(?i:cvv2?|cvc2?|csc|cvn|security code)(?:[ ](?:is|code|no\.?))?[ ]?[:：#=-]?[ ]?(\d{3,4})(?![\d.,/-]\d|\d)"), Category.BANK),
    (re.compile(r"(?:名義人?|カード名|口座名義人?|держател[ья](?:[ ]карты)?|владелец(?:[ ]карты)?|예금주|소유자|명의자?|(?i:card ?holder|name on card))(?:[ ]?name)?[ 　]*[:：]?[ 　]*([A-Z][A-Z'-]*(?:[ ][A-Z][A-Z'-]*){1,3})(?![A-Za-z])"), Category.PERSON),
    # what3words
    (re.compile(r"(?:///|(?i:what3words|w3w)[ :/]{1,5})([a-zà-ÿа-яё]{3,16}\.[a-zà-ÿа-яё]{3,16}\.[a-zà-ÿа-яё]{3,16})(?![.\w/])"), Category.ADDRESS),
    # Payroll and staff numbers.
    (re.compile(r"(?:사번|사원[ ]?번호|직원[ ]?번호|교번|군번|학번|수험번호|社員番号|職員番号|学籍番号|受験番号|табельный(?:[ ]номер)?|таб\.[ ]?№)[ 　\t]*[:：№]?[ 　\t]*([A-Z]{0,3}[ -]?\d{2,4}-?\d{2,9})(?!\d)"), Category.ID),
    (re.compile(r"(?i:(?<![a-z])(?:payroll|employee|staff|personnel|student|pupil|badge|collar|candidate)[ ](?:no\.?|number|id|#))[ \t]*[:#]?[ \t]*([A-Z]{0,4}-?\d{3,10})(?!\d)"), Category.ID),
    (re.compile(r"(?i:(?<![a-z])(?:ni(?:no)?|n\.i\.|national insurance)(?:[ ](?:no\.?|number))?)[ \t]*[:#]?[ \t]*([A-Z]{2}[ ]?\d{2}[ ]?\d{2}[ ]?\d{2}[ ]?[A-D])(?![A-Za-z0-9])"), Category.GOV_ID),
    (re.compile(r"(?i:(?<![a-z])(?:acc(?:oun)?t?\.?|a/c)(?:[ ](?:no\.?|number|num))?)[ \t]*[:#]?[ \t]*(\d{8})(?!\d|[.,]\d)"), Category.BANK),
    (re.compile(r"(?:免許証?|許可証?)(?:番号)?[ 　]*[:：]?[ 　]*第?[ 　]?(\d{6,12})[ 　]?号"), Category.GOV_ID),
    # "Victim: T. ORWELL", "ACHEBE, D".
    (re.compile(r"(?i:(?<![a-z])(?:victim|suspect|witness|complainant|driver|passenger|casualty|patient|employee|client|tenant|pupil|student|claimant|defendant|applicant|name))[ \t]*[:：][ \t]*((?:[A-Z]\.[ ]?){1,3}[A-Z][A-Z'’-]{2,}|[A-Z][A-Z'’-]{2,},[ ][A-Z](?![A-Za-z])(?=[ ]*(?:[.\n(]|$|[ ]{2}))\.?(?:[ ]?[A-Z]\.?(?![A-Za-z]))?)"), Category.PERSON),
    # "у дома 12 по улице Мира"
    (re.compile(r"(?<![А-Яа-яЁё])((?:дом[а-я]{0,2}|квартир[а-я]{1,2})[ ]?(?:№[ ]?)?\d{1,4}[а-яА-Я]?(?:/\d+)?[ ]по[ ](?:улиц[еы]|ул\.|проспекту|пр-ту|переулку|пер\.|шоссе|бульвару|набережной|проезду)[ ][А-ЯЁ][а-яё-]+(?:[ ][А-ЯЁ][а-яё-]+)?)"), Category.ADDRESS),
    # A building and room after a Japanese block number.
    (re.compile(r"(?<=\d[-－]\d)[ 　]((?=[a-zA-Z]*[一-龯ァ-ヶーぁ-ん])[一-龯ァ-ヶーa-zA-Zぁ-ん]{2,20}[ 　]?\d{1,4}(?:号室?)?)(?![\d-])"), Category.ADDRESS),
    # The reading in brackets after a name: 小鳥遊 陽菜(たかなし ひな)
    (re.compile(r"(?<=[一-龯々])[（(]((?:[ぁ-んー]{2,8}|[ァ-ヶー]{2,8})[ 　](?:[ぁ-んー]{1,8}|[ァ-ヶー]{1,8}))[）)]"), Category.PERSON),
    (re.compile(rf"(?:担任|副担任|校長|教頭|園長|顧問|担当|主治医|執刀医|施術者|記入者|作成者|届出人|申請者|請求者|受取人|依頼主|差出人)[ 　]*[:：]?[ 　]*({_STARTS}(?:{_FAMILY})[ 　][一-龯々ぁ-んァ-ヶー]{{1,4}})(?=[ 　\n(（、。]|$)"), Category.PERSON),
)


class DailyPaperDetector:
    name = "daily_papers"

    def detect(self, text: str) -> list[TextSpan]:
        found = {(*m.span(1), category) for rule, category in _RULES for m in rule.finditer(text)}
        return [TextSpan(start=a, end=b, text=text[a:b], category=c, confidence=0.86, sources=[Source.STRUCTURE]) for a, b, c in sorted(found, key=lambda f: f[:2])]
