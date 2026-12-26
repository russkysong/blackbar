"""Exported data that labels its own values: CSV with a header, JSON, XML, settings, contact cards and log lines."""

from __future__ import annotations

import re

from redactor.detection.latin_names import _known
from redactor.models import Category, Source, TextSpan

_KEYS: dict[Category, str] = {
    Category.PERSON: "fullname firstname lastname surname forename givenname familyname middlename maidenname first last middle contactname patient patientname customername clientname employeename "
                     "ownername nok nextofkin emergencycontact holder cardholder accountholder recipient recipientname sender sendername guardian parent spouse fio фио имя фамилия отчество клиент пациент получатель "
                     "성명 이름 성함 고객명 환자명 직원명 사원명 신청인 수령인 받는분 보내는분 예금주 보호자 보호자명 담당자 담당자명 비상연락 비상연락처 氏名 名前 お名前 姓 名 氏 フリガナ ふりがな カナ 氏名カナ 担当者 患者名 顧客名 受取人 保護者",
    Category.PHONE: "phone phoneno phonenumber tel telephone telno mobile mobileno mobilephone cell cellphone homephone workphone fax contactno contactnumber whatsapp телефон тел мобильный 연락처 전화 전화번호 휴대폰 휴대전화 핸드폰 電話 電話番号 携帯 携帯電話 連絡先",
    Category.DATE: "dob dateofbirth birth birthdate birthday bday born датарождения деньрождения 생년월일 생일 生年月日 誕生日",
    Category.ADDRESS: "addr address address1 address2 addressline1 addressline2 line1 line2 street streetaddress homeaddress postcode postalcode zip zipcode адрес индекс 주소 자택주소 상세주소 우편번호 住所 現住所 郵便番号",
    Category.ID: "uid userid user username login loginid account accountid customerid clientid patientid employeeid staffid memberid mrn handle логин 아이디 사번 회원번호 고객번호 환자번호 会員番号 社員番号 患者番号",
    Category.GOV_ID: "ssn nhs nhsno nhsnumber nino nationalid passport passportno passportnumber drivinglicence driverslicense taxid снилс snils инн паспорт passportnum 주민등록번호 주민번호 여권번호 운전면허번호 マイナンバー 個人番号 旅券番号",
    Category.BANK: "iban accountno accountnumber bankaccount sortcode cardnumber cardno card pan cvv cvc 계좌 계좌번호 카드번호 口座番号 カード番号 счет счёт номеркарты",
}
_CATEGORY = {key: category for category, keys in _KEYS.items() for key in keys.split()}
# A package or a file has a "name" too, so it takes other personal labels beside it.
_GENERIC = frozenset({"name", "nom", "nombre"})
_CERTAIN = frozenset({"dob", "dateofbirth", "surname", "forename", "firstname", "lastname", "phone", "mobile", "tel", "telephone", "ssn", "nhs", "address", "addr", "postcode", "birthdate"})
_NOBODY = re.compile(r"(?i)(?:null|none|nil|n/?a|nan|true|false|unknown|undefined|string|text|varchar.*|int(?:eger)?|number|date|required|optional|yes|no|-+|\.+|\?+|root|admin|administrator|postgres|user|guest|test|system|anonymous|nobody|ubuntu|"
                     r"없음|미상|해당없음|нет|なし|不明|x+|\*+|<.*>|\{.*\}|\$.*|%.*|your.*|example.*|foo|bar|john doe)")
_CAPITAL = re.compile(r"(?:(?:Mr|Mrs|Ms|Dr|Prof)\.?[ ])?[A-ZÀ-ÞА-ЯЁ][\w.'’-]*(?:[ ][A-Za-zÀ-ÿА-Яа-яЁё][\w.'’-]*){0,4}|[A-ZÀ-ÞА-ЯЁ][\w'’-]+,[ ]?[A-ZÀ-ÞА-ЯЁ][\w.'’ -]{1,30}")
_EASTERN = re.compile(r"[가-힣一-龯々ぁ-んァ-ヶー]{1,12}(?:[ 　・][가-힣一-龯々ぁ-んァ-ヶー]{1,12}){0,3}(?:[ ]?\([가-힣]{1,3}\))?")


def _key(label: str) -> str:
    return re.sub(r"[\s_\-./:*#()\"'№]+", "", label).lower()


def _fits(category: Category, value: str) -> bool:
    if not value or len(value) > 90 or _NOBODY.fullmatch(value):
        return False
    digits = sum(c.isdigit() for c in value)
    if category is Category.PERSON:
        return digits == 0 and bool(_CAPITAL.fullmatch(value) or _EASTERN.fullmatch(value))
    if category is Category.PHONE:
        return 7 <= digits <= 15 and bool(re.fullmatch(r"[+\d() .\-－]+(?:[ ]?(?:x|ext\.?)[ ]?\d+)?", value))
    if category is Category.DATE:
        return digits >= 5 and bool(re.fullmatch(r"[\w /.,\-年月日년월일]+(?:T[\d:.Z+-]+)?", value))
    if category is Category.ADDRESS:
        return (digits >= 1 and len(value) >= 3 or len(value) >= 10) and not re.match(r"0x|localhost|\w+://|\d{1,3}(?:\.\d{1,3}){3}|[\w.-]*:\d+$|[\w.-]+@", value)
    if category is Category.ID:
        return bool(re.fullmatch(r"[\w.@-]{4,40}", value)) and (digits >= 3 or bool(re.fullmatch(r"[a-z]{2,}[._][a-z]{2,}", value)))
    return digits >= 3 and len(value) <= 40


# "key": "value", <key>value</key>, key=value
_PAIR = re.compile(
    r"[\"']([^\"'\n:{}\[\],]{1,30})[\"'][ \t]*:[ \t]*(?:\"([^\"\n]{1,120})\"|'([^'\n]{1,120})'|(\d{5,20})(?=[\s,}\]]))"
    r"|<([A-Za-zА-Яа-я가-힣一-龯_:-]{2,30})(?:[ ][^<>\n]{0,80})?>([^<>\n]{1,120})</"
    r"|(?<![\w?&./-])([A-Za-z_]{2,20})=(?:\"([^\"\n]{1,80})\"|([^\s\"'&;,)]{3,60}))")
# "비상연락 | 산미령(모) 010-…": a label and its value on one line
_ROW = re.compile(r"(?m)^[ \t|]*([^|\t\n]{1,16}?)[ ]*[|\t][ ]*([^|\t\n]{2,90}?)[ ]*\|?$")
_CARD = re.compile(r"(?m)^(N|FN|TEL|ADR|BDAY|EMAIL|NICKNAME)(?:;[^:\n]{0,60})?:([^\n\r]{2,160})")
_CARD_KIND = {"N": Category.PERSON, "FN": Category.PERSON, "NICKNAME": Category.PERSON, "TEL": Category.PHONE, "ADR": Category.ADDRESS, "BDAY": Category.DATE, "EMAIL": Category.EMAIL}


def _cells(line: str, separator: str) -> list[tuple[int, int]]:
    """Start and end of every cell, without quotes and spaces around it."""
    out, start, quoted = [], 0, False
    for i, c in enumerate(line + separator):
        if c == '"':
            quoted = not quoted
        elif c == separator and not quoted or i == len(line):
            out.append((start, min(i, len(line))))
            start = i + 1
    trimmed = []
    for a, b in out:
        while a < b and line[a] in " \t\"'":
            a += 1
        while b > a and line[b - 1] in " \t\"'\r":
            b -= 1
        trimmed.append((a, b))
    return trimmed


def _tables(text: str) -> list[tuple[int, int, Category]]:
    found: list[tuple[int, int, Category]] = []
    header: list[Category | None] = []
    separator = ""
    at = 0
    for line in text.split("\n"):
        if separator:
            cells = _cells(line, separator) if line.count(separator) >= max(1, len(header) - 2) else []
            if not cells:
                header, separator = [], ""
            for n, (a, b) in enumerate(cells[:len(header)]):
                # A comma left unquoted in the last column belongs to that column.
                if n == len(header) - 1 and header[n] is Category.ADDRESS:
                    b = max(b, cells[-1][1])
                if header[n] is not None and _fits(header[n], line[a:b]):
                    found.append((at + a, at + b, header[n]))
        if not separator and len(line) < 600:
            for mark in ("\t", ";", "|", ","):
                if line.count(mark) < 1:
                    continue
                keys = [_key(line[a:b]) for a, b in _cells(line, mark)]
                kinds = [Category.PERSON if k in _GENERIC else _CATEGORY.get(k) for k in keys]
                if sum(k is not None for k in kinds) >= 2 and len({k for k in keys if k}) == len([k for k in keys if k]) and all(len(k) <= 24 for k in keys):
                    header, separator = kinds, mark
                    break
        at += len(line) + 1
    return found


class ExportedDataDetector:
    name = "exported_data"

    def detect(self, text: str) -> list[TextSpan]:
        found = _tables(text)
        pairs = []
        for m in _PAIR.finditer(text):
            groups = [n for n in range(1, 10) if m.group(n) is not None]
            pairs.append((m.start(), _key(m.group(groups[0]).split(":")[-1]), *m.span(groups[1])))
        personal = [at for at, key, _, _ in pairs if key in _CERTAIN or any("가" <= c <= "힣" for c in key) and key in _CATEGORY]
        for at, key, a, b in pairs:
            value = text[a:b].strip()
            a += len(text[a:b]) - len(text[a:b].lstrip())
            b = a + len(value)
            category = _CATEGORY.get(key)
            if key in _GENERIC or key in ("first", "last", "middle", "sender", "recipient", "holder", "parent", "patient"):
                near = any(abs(at - other) < 400 for other in personal)
                category = Category.PERSON if near or " " in value and value.split()[0].lower() in _known() else None
            if category is not None and _fits(category, value):
                found.append((a, b, category))
        for m in _ROW.finditer(text):
            category = _CATEGORY.get(_key(m.group(1)))
            if category is None or _key(m.group(2)) in _CATEGORY:
                continue
            if _fits(category, m.group(2)):
                found.append((*m.span(2), category))
            elif category is Category.PERSON and (name := re.match(r"[가-힣]{2,4}(?=[ ]?\()", m.group(2))):
                found.append((m.start(2), m.start(2) + name.end(), category))
        if "BEGIN:VCARD" in text:
            for m in _CARD.finditer(text):
                kind = _CARD_KIND[m.group(1)]
                found += [(m.start(2) + p.start(), m.start(2) + p.end(), kind) for p in re.finditer(r"[^;\r]{2,}", m.group(2))]
        return [TextSpan(start=a, end=b, text=text[a:b], category=c, confidence=0.86, sources=[Source.STRUCTURE], subtype="name_list" if c is Category.PERSON else None)
                for a, b, c in sorted(set(found), key=lambda f: f[:2])]
