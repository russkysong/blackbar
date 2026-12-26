"""Names in the "Name" column of a table, or beside "Name" in a form, however unusual they are.

Word, Excel and most PDF tables reach the detectors as one cell per line with the empty
cells gone. The heading says which column holds people; the kinds of the cells in the
first full row (number, address, words) say where each later row begins again.
"""

from __future__ import annotations

import re

from redactor.detection.korean_names import _COMPOUND_SURNAMES
from redactor.models import Category, Source, TextSpan


def _words(*lines: str) -> frozenset[str]:
    return frozenset(w for line in lines for w in line.split("|"))


_NAME_HEADINGS = _words(
    "성명|이름|성함|직원명|사원명|환자명|고객명|회원명|학생명|신청인|신청자|수령인|보호자|예금주|담당자|담당자명|성명(한글)|이름(한글)|참석자|근무자|교육생|수강생|입주자|세대주|배우자|비상연락처|비상연락망|긴급연락처|긴급연락인|법정대리인|추천인|피보험자|계약자|임차인|임대인|환자|고객|입금자|입금자명|송금인|송금자|받는분|보내는분|수취인",
    "氏名|名前|お名前|社員名|従業員名|患者名|顧客名|会員名|生徒名|担当者|担当者名|参加者|出席者|申込者|保護者|受講者|姓名|姓|名|フリガナ|ふりがな|氏名(カナ)|緊急連絡先|緊急連絡人|世帯主|配偶者|名義人|口座名義|被保険者|契約者|紹介者|患者",
    "фио|ф.и.о.|фамилия|имя|отчество|фамилия, имя, отчество|фамилия имя отчество|фамилия и имя|сотрудник|пациент|клиент|ученик|участник|ф. и. о.|контактное лицо|супруг|супруга|законный представитель|заявитель|получатель|фамилия, имя|экстренный контакт",
    "name|full name|first name|last name|surname|forename|given name|family name|middle name|employee|employee name|patient|patient name|client name|customer name|"
    "contact|contact name|contact person|member|member name|student|student name|attendee|participant|tenant|passenger|staff name|next of kin|emergency contact|known as|preferred name|maiden name|previous name|former name|also known as|spouse|partner|guardian|parent|parent/guardian|carer|gp|"
    "doctor|consultant|key worker|social worker|applicant|applicant name|claimant|insured|policyholder|account holder|beneficiary|referee|witness|line manager|landlord|tenant name")
# Beside these the "names" are goods, files or firms.
_NOT_PEOPLE = _words(
    "수량|단가|가격|규격|품목|품명|모델|단위|재고|파일|버전|크기|数量|単価|価格|型番|品名|単位|在庫|サイズ|количество|цена|артикул|ед.|наименование|"
    "qty|quantity|price|unit price|unit|sku|stock|version|size|model|file|path|description|value|default|type|parameter|data type|required|license|url")
_HEADINGS = _NAME_HEADINGS | _NOT_PEOPLE | _words(
    "번호|no|no.|no|순번|연번|부서|소속|직급|직위|직책|직무|내선|전화|전화번호|연락처|휴대폰|이메일|주소|생년월일|성별|나이|입사일|비고|서명|학년|반|호실|동호수|사번|학번|관계|날짜|일자|금액|계좌번호|은행|담당|업무|지역|상태|등급|주민등록번호|주민번호|외국인등록번호|여권번호|본적|등록기준지|국적|직업|직장|직장명|근무처|전공|학력|최종학력|경력|이메일주소|휴대전화|휴대폰번호|핸드폰|자택|한자|(한자)|(한글)|한글|영문|(영문)|동거여부|계좌|은행명|혈액형|병명|진단명|진료과|날인|서명란|주소지|가입일|퇴사일",
    "番号|部署|所属|役職|内線|電話|電話番号|携帯|メール|住所|生年月日|性別|年齢|入社日|備考|続柄|学年|組|日付|金額|部屋|社員番号|職種|区分|状況|連絡先|署名|印|職業|国籍|本籍|勤務先|携帯電話|自宅|自宅電話|メールアドレス|郵便番号|現住所|口座番号|銀行名|血液型|診断名|診療科|退社日|学校名|保険証番号|旅券番号",
    "№|п/п|№ п/п|отдел|должность|телефон|адрес|дата|дата рождения|email|e-mail|почта|возраст|пол|примечание|подпись|сумма|класс|город|статус|паспорт|инн|снилс|профессия|гражданство|место работы|место рождения|место жительства|образование|группа крови|диагноз|дата приёма|дата приема|электронная почта|мобильный телефон|кем выдан|серия|номер|банк|счёт|счет",
    "#|id|department|dept|dept.|role|title|job title|position|city|country|state|phone|phone number|mobile|telephone|email address|address|dob|date of birth|age|sex|gender|start date|"
    "extension|ext|ext.|date|notes|remarks|comments|status|team|office|location|room|class|grade|relationship|relation|signature|amount|salary|account|employee id|staff no.|employer|occupation|nationality|company|shift|manager|home address|home phone|mobile phone|mobile number|contact number|telephone number|tel|tel.|e-mail|email|postcode|zip code|place of birth|marital status|"
    "nhs number|national insurance number|ni number|passport number|passport no.|social security number|ssn|account number|sort code|bank|allergies|medication|diagnosis|blood type|job|workplace|school|year group|end date|reference|ref|ref.|policy number")

_KO = r"[가-힣]{2,5}|[가-힣](?: [가-힣]){1,3}|[가-힣]{1,2} [가-힣]{1,3}"
_JA = r"[一-龯々ヶ〆ぁ-んァ-ヶー]{1,6}(?:[ 　・][一-龯々ぁ-んァ-ヶー]{1,6}){0,2}"
_RU = r"[А-ЯЁ][а-яё]+(?:-[А-ЯЁ][а-яё]+)?(?:[ ](?:[А-ЯЁ][а-яё]+(?:-[А-ЯЁ][а-яё]+)?|[А-ЯЁ]\.(?:[ ]?[А-ЯЁ]\.)?)){0,3}"
_LATIN = r"(?:(?:Dr|Mr|Mrs|Ms|Prof)\.? )?[A-ZÀ-ÞĀ-Ž][\w'’.-]*(?:,? (?:(?:de|da|del|van|von|der|den|bin|al|la|le|dos|di|el)\b ?)*[A-ZÀ-ÞĀ-Ž][\w'’.-]*){0,4}"
_NAME_SHAPE = re.compile(rf"(?:{_KO}|{_JA}|{_RU}|{_LATIN})(?=[ 　]?(?:[(（][^()（）]{{1,30}}[)）])?[ 　,/]*(?:[+(]?\d[\d ()+-]{{6,20}})?$)")
_NEVER = re.compile(
    r"(?:.*(?:팀|부서|센터|지점|본부|합계|소계|이하|없음|미정|공석|동일|상동|部|課|係|室|店|合計|小計|未定|なし|同上|空席)|[외총계무])$"
    r"|(?i:(?:the|a|an|my|our|your)\b.*|.*\b(?:services?|team|office|department|desk|support|centre|center|project|form|details|manager|reception|line|street|road|above|below|applicable)\b.*)$"
    r"|(?:본인|배우자|자녀|부모|부친|모친|남편|아내|아들|형제|자매|가족|지인|보호자|해당|기타|상기|本人|妻|夫|父|母|長男|長女|次男|次女|兄|弟|姉|妹|子|祖父|祖母|家族|友人|同居|別居|該当)$"
    r"|(?i:self|husband|wife|mother|father|brother|sister|son|daughter|friend|parents?|sheet ?\d*|мать|отец|брат|сестра|муж|жена|сын|дочь|лист ?\d*)$"
    r"|(?i:total|subtotal|n/?a|none|vacant|tbd|tbc|unknown|various|same|see .*|итого|всего|нет|вакансия|department|yes|no|male|female)$")


def _key(cell: str) -> str:
    cell = re.sub(r"(?<=\w)[ 　]*[(（](?:한자|한글|영문|국문|漢字|カナ|かな|フリガナ|ふりがな|print|printed|in full|полностью)[)）]$", "", cell.strip(), flags=re.I)
    return re.sub(r"\s+", " ", re.sub(r"(?<=[가-힣一-龯])[ 　]+(?=[가-힣一-龯])", "", cell)).strip(" *:：").lower()


def _kind(cell: str) -> str:
    solid = [c for c in cell if c.isalnum()]
    if "@" in cell:
        return "mail"
    return "number" if not solid or sum(c.isdigit() for c in solid) * 2 >= len(solid) else "words"


def _is_name(cell: str) -> bool:
    cell = cell.strip()
    return bool(2 <= len(cell) <= 48 and _NAME_SHAPE.match(cell) and not _NEVER.match(cell) and _key(cell) not in _HEADINGS)


def _beside_labels(cells: list[tuple[int, str]], keys: list[str]) -> list[tuple[int, str]]:
    """A form: "Name | Thandiwe Mokoena | Date of birth | 14 March 1987"."""
    out = []
    for i in range(len(cells) - 1):
        value = cells[i + 1][1]
        if keys[i] not in _NAME_HEADINGS or keys[i + 1] in _HEADINGS or not _is_name(value):
            continue
        # One more label at its place in the pattern: label, value, label.
        near = [keys[n] for n in (i - 2, i + 2) if 0 <= n < len(keys)]
        inside = i == 0 or keys[i - 1] not in _HEADINGS
        if inside and any(k in _HEADINGS for k in near) and not set(near) & _NOT_PEOPLE:
            out.append(cells[i + 1])
    return out


_POSTS = _words("조장|조원|반장|부반장|팀장|팀원|당번|주번|근무자|대기자|야간|주간|오전|오후|발표자|사회자|기록자|진행자|심판|선수|선발|후보|강사|조교|A조|B조|C조|1조|2조|3조|4조",
                "班長|副班長|班員|当番|日直|日勤|夜勤|早番|遅番|中番|司会|書記|発表者|選手|審判|A班|B班|C班|1班|2班|3班")
_ROSTER_NAME = re.compile(rf"(?:{'|'.join(sorted(_COMPOUND_SURNAMES))})[가-힣]{{1,2}}|[가-힣]{{3}}|[一-龯々]{{1,3}}[ 　]?[一-龯々ぁ-んァ-ヶー]{{1,4}}")


def _on_a_roster(cells: list[tuple[int, str]], keys: list[str]) -> list[tuple[int, str]]:
    """A row led by a post, then one person for each team or day: "조장 | 편소이 | 제갈윤"."""
    from redactor.detection.japanese_names import _SURNAMES
    from redactor.detection.korean import _KOREAN_PERSON_COMMON_WORDS, _KOREAN_SURNAMES

    def person(cell: str) -> bool:
        if not _ROSTER_NAME.fullmatch(cell) or not _is_name(cell) or cell in _KOREAN_PERSON_COMMON_WORDS:
            return False
        return cell[:2] in _COMPOUND_SURNAMES or cell[0] in _KOREAN_SURNAMES or cell[:2] in _KOREAN_SURNAMES or any(cell[:n] in _SURNAMES for n in (3, 2))

    posts = {_key(p) for p in _POSTS}
    out = []
    for i, key in enumerate(keys):
        if key not in posts:
            continue
        end = i + 1
        while end < len(cells) and end - i <= 8 and _ROSTER_NAME.fullmatch(cells[end][1].strip()) and keys[end] not in posts:
            end += 1
        row = cells[i + 1:end]
        known = sum(person(cell.strip()) for _, cell in row)
        if len(row) >= 2 and known >= 2 and known * 3 >= len(row) * 2:
            out += [c for c in row if _is_name(c[1])]
    return out


def _read_rows(cells: list[str], start: int, kinds: list[str], column: int, limit: int) -> tuple[list[int], int]:
    """Indexes of the name cells and how many cells the rows took up."""
    found, at, idle = [], start, 0
    while at < len(cells) and len(found) < limit and idle < 2:
        row_at, name, taken = at, None, 0
        for c, kind in enumerate(kinds):
            if row_at >= len(cells):
                break
            cell = cells[row_at]
            if _kind(cell) != kind or c == column and not _is_name(cell):
                continue
            if c == column:
                name = row_at
            row_at += 1
            taken += 1
        if taken * 2 < len(kinds) or not taken:
            break
        idle = 0 if name is not None else idle + 1
        if name is not None:
            found.append(name)
        at = row_at
    return found, at - start


def _joined_labels(cells: list[tuple[int, str]]) -> list[tuple[int, str]]:
    """A narrow PDF column breaks a label: "Date of", "birth"; "성", "명"."""
    out, i = [], 0
    while i < len(cells):
        for n in (3, 2):
            parts = [c.strip() for _, c in cells[i:i + n]]
            if len(parts) == n and sum(map(len, parts)) <= 30 and _key(" ".join(parts)) in _HEADINGS and not all(_key(p) in _HEADINGS for p in parts):
                out.append((cells[i][0], " ".join(parts)))
                i += n
                break
        else:
            out.append(cells[i])
            i += 1
    return out


def _one_cell_a_line(lines: list[tuple[int, str]]) -> list[tuple[int, str]]:
    cells = _joined_labels([(at, line) for at, line in lines if line.strip()])
    texts, keys = [c for _, c in cells], [_key(c) if len(c) <= 40 else "" for _, c in cells]
    out = _beside_labels(cells, keys) + _on_a_roster(cells, keys)
    table = range(0)
    every_kind, labels = [_kind(t) for t in texts], [k in _HEADINGS for k in keys]
    for i, key in enumerate(keys):
        if key not in _NAME_HEADINGS or i in table:
            continue
        first, last = i, i
        while first and i - first < 15 and keys[first - 1] in _HEADINGS:
            first -= 1
        while last + 1 < len(keys) and last - i < 15 and keys[last + 1] in _HEADINGS:
            last += 1
        run = last - first + 1
        best: tuple[tuple[bool, int, int], int, list[str], int] | None = None
        for column in range(0, min(i, 9) + 1):
            for width in range(max(2, column + 1), 15):
                head, body = i - column, i - column + width
                if body + width > len(texts):
                    break
                if labels[body]:
                    continue
                heading = keys[head:body]
                if set(heading) & _NOT_PEOPLE or any(kind != "words" and not label for kind, label in zip(every_kind[head:body], labels[head:body])):
                    continue
                known = head == first and width == run
                # Without a number to count by, only a heading row of known words gives the width.
                kinds = every_kind[body:body + width]
                if not known and (len(set(kinds)) < 2 or sum(labels[head:body]) * 2 < width):
                    continue
                found, took = _read_rows(texts, body, kinds, column, 8)
                if len(found) < (1 if known else 2):
                    continue
                score = (known, took, -width)
                if best is None or score > best[0]:
                    best = (score, body, kinds, column)
        if best:
            _, body, kinds, column = best
            found, took = _read_rows(texts, body, kinds, column, 100_000)
            out += [cells[n] for n in found]
            table = range(body, body + took)
    # The same name in Chinese characters under it: "편소이", "(片素伊)".
    after = {at: n + 1 for n, (at, _) in enumerate(cells)}
    for at, cell in list(out):
        n = after[at]
        if n < len(cells) and re.fullmatch(r"[가-힣]{2,4}", cell.strip()) and re.fullmatch(rf"[(（]?[一-龥]{{{len(cell.strip())}}}[)）]?", texts[n].strip()):
            out.append((cells[n][0] + len(texts[n]) - len(texts[n].lstrip(" (（")), texts[n].strip(" ()（）")))
    return out


def _cells(lines: list[tuple[int, str]]) -> list[tuple[int, str]]:
    """Rows written on one line with "|" or tabs, taken apart into their cells."""
    out = []
    for at, line in lines:
        if line.count("|") < 2 and "\t" not in line.strip():
            out.append((at, line))
            continue
        out += [(at + m.start(), m.group()) for m in re.finditer(r"[^|\t]+", line) if not re.fullmatch(r"[\s:+=-]*", m.group())]
    return out


_SPLITS = (re.compile(r"[ ]*\t[ ]*"), re.compile(r"[ ]*\|[ ]*"), re.compile(r"[ 　]{2,}"), re.compile(r"[ 　]"))


_SEAL = re.compile(r"[(（]?(?:인|印|서명|サイン)[)）]|㊞")
_ANY_HEADING = "|".join(sorted((re.escape(h).replace(r"\ ", "[ ]") for h in _HEADINGS if len(h) > 1 and h not in _NOT_PEOPLE), key=len, reverse=True))
_NAME_LABEL = "|".join(sorted((re.escape(h).replace(r"\ ", "[ ]") for h in _NAME_HEADINGS if len(h) > 1), key=len, reverse=True))
# "Name Thandiwe Mokoena Date of birth 14 March 1987": another label, a relation or a number closes the name.
_LABEL_THEN_NAME = re.compile(
    rf"(?<![\w-])(?i:{_NAME_LABEL})[ 　]+(?=(\S[^\n:：]{{1,40}}?)(?:[ 　]+(?i:{_ANY_HEADING})(?![\w-])|[ 　]*[(（]|[ 　]+[+(]?\d))")


def _form_on_one_line(text: str) -> list[tuple[int, str]]:
    from redactor.detection.name_lists import japanese_surname, surname_known

    out = []
    for m in _LABEL_THEN_NAME.finditer(text):
        value = m.group(1)
        if re.match(r"[一-龯]", value) and not japanese_surname(value) or re.match(r"[А-ЯЁ]", value) and len(value.split()) < 2:
            continue
        if re.fullmatch(r"[가-힣]{2}", value):
            continue
        if value.isascii() and len(value.split()) < 2 and not re.match(r"(?i:known|also|preferred|first|last|given|family|fore|sur|middle|maiden)", m.group()):
            continue
        if _is_name(value) and surname_known(value) and not any(_key(w) in _HEADINGS for w in value.split()):
            out.append((m.start(1), value))
    return out


def _roster_on_one_line(lines: list[tuple[int, str]]) -> list[tuple[int, str]]:
    out = []
    for at, line in lines:
        words = [(at + m.start(), m.group()) for m in re.finditer(r"\S+", line)]
        if 3 <= len(words) <= 9 and all(_ROSTER_NAME.fullmatch(w) for _, w in words[1:]):
            out += _on_a_roster(words, [_key(w) for _, w in words])
    return out


_WEEKDAY = re.compile(r"(?i:(?:mon|tues?|wed(?:nes)?|thu(?:rs)?|fri|sat(?:ur)?|sun)(?:day)?)[.,]?")
_CLASSES = frozenset("zumba pilates hiit crossfit spinning yoga maths ict pshe stem esol bodypump aquafit capoeira barre qigong reiki".split())


def _rota(lines: list[tuple[int, str]]) -> list[tuple[int, str]]:
    """First names under weekdays: "Early | Thandiwe | Bjarne". Words from the dictionary are shifts, rooms or lessons."""
    from redactor.detection.precision import looks_distinctive

    words = [(at + m.start(), m.group()) for at, line in lines if len(line) <= 120 for m in re.finditer(r"\S+", line)]
    out, i = [], 0
    while i < len(words):
        n = i
        while n < len(words) and _WEEKDAY.fullmatch(words[n][1]):
            n += 1
        if n - i < 3:
            i = n + 1
            continue
        names, others = [], 0
        for at, word in words[n:n + 300]:
            if not re.fullmatch(r"[A-ZÀ-Þ][a-zà-ÿ]{2,}(?:[-'’][A-Z]?[a-z]+)?[,;]?", word):
                others += word.islower()
                if others > 12:
                    break
            elif word.lower().strip(",;") not in _CLASSES and looks_distinctive(word.strip(",;")):
                names.append((at, word.strip(",;")))
        if len(names) >= 3 and others <= len(names):
            out += names
        i = n
    return out


def _one_row_a_line(lines: list[tuple[int, str]]) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    for n, (_, line) in enumerate(lines):
        if len(line) > 300 or not any(h in line.lower() for h in ("성명", "이름", "명", "氏名", "名", "者", "фио", "фам", "имя", "name", "patient", "employee", "contact")):
            continue
        for split in _SPLITS:
            heading = [_key(c) for c in split.split(line.strip(" |"))]
            columns = [c for c, k in enumerate(heading) if k in _NAME_HEADINGS]
            known = sum(k in _HEADINGS for k in heading)
            if len(heading) < 2 or not columns or known < max(2, len(heading) / 2) or set(heading) & _NOT_PEOPLE:
                continue
            found: list[tuple[int, str]] = []
            misses = 0
            for at, row in lines[n + 1:]:
                if re.fullmatch(r"[\s|:+=-]*", row):
                    continue
                lead = len(row) - len(row.lstrip(" |"))
                body = row.strip(" |")
                bounds, last = [], 0
                for m in split.finditer(body):
                    bounds.append((last, m.start()))
                    last = m.end()
                bounds.append((last, len(body)))
                if len(bounds) != len(heading):
                    misses += 1
                    if misses > 1:
                        break
                    continue
                misses = 0
                row_cells = [body[slice(*b)] for b in bounds]
                # Split at single spaces, only a number tells a row of a table from a line of words.
                if any(_key(c) in _HEADINGS for c in row_cells) or split is _SPLITS[-1] and all(_kind(c) == "words" and not _SEAL.fullmatch(c) for c in row_cells):
                    continue
                found += [(at + lead + bounds[c][0], body[slice(*bounds[c])]) for c in columns if _is_name(body[slice(*bounds[c])])]
            if len(found) >= (2 if split is _SPLITS[-1] else 1):
                out += found
                break
    return out


class NameColumnDetector:
    name = "name_columns"

    def detect(self, text: str) -> list[TextSpan]:
        lines, at = [], 0
        for line in re.split(r"[\n\f]", text):
            lines.append((at, line))
            at += len(line) + 1
        out, seen, cells = [], set(), _cells(lines)
        for start, cell in _one_cell_a_line(cells) + _one_row_a_line(lines) + _form_on_one_line(text) + _roster_on_one_line(lines) + _rota(cells):
            lead = len(cell) - len(cell.lstrip())
            shape = _NAME_SHAPE.match(cell.strip())
            cell = shape.group().rstrip(" 　,/") if shape else cell.strip()
            start += lead
            # "편소이 (片素伊)": the same name in Chinese characters beside it.
            if hanja := re.match(rf"[ ]?[(（]([一-龥]{{{len(cell)}}})[)）]", text[start + len(cell):start + 2 * len(cell) + 4]) if re.fullmatch(r"[가-힣]{2,4}", cell) else None:
                a = start + len(cell) + hanja.start(1)
                out.append(TextSpan(start=a, end=a + len(cell), text=hanja.group(1), category=Category.PERSON, confidence=0.9,
                                    sources=[Source.STRUCTURE], subtype="name_column"))
            if (start, cell) in seen:
                continue
            seen.add((start, cell))
            out.append(TextSpan(start=start, end=start + len(cell), text=cell, category=Category.PERSON, confidence=0.9,
                                sources=[Source.STRUCTURE], subtype="name_column"))
        return out
