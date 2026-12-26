"""The basics of letters in German, French, Spanish, Italian, Portuguese, Dutch and Vietnamese.

Names behind a title, birthdays, phones and identity numbers behind their label, and streets.
"""

from __future__ import annotations

import re

from redactor.models import Category, Source, TextSpan

_UP = "A-ZÀ-ÖØ-ÞĀĂĄĆČĎĐĒĖĘĚĞĢĪĮİĶĹĻĽŁŃŅŇŌŐŒŔŘŚŞŠŢŤŪŮŰŲŹŻŽƠƯẠ-Ỹ"
_LOW = "a-zß-öø-ÿāăąćčďđēėęěğģīįıķĺļľłńņňōőœŕřśşšţťūůűųźżžơưạ-ỹ"
_W = rf"[{_UP}][{_LOW}]+(?:[-'’][{_UP}][{_LOW}]+){{0,2}}"
_JOIN = r"(?:(?:von|van|der|den|de|del|della|di|da|dos|das|do|la|le|du|des|ten|ter|zu|zur|y|e)[ ]){0,3}"
_NAME = rf"{_JOIN}{_W}(?:[ ]{_JOIN}{_W}){{0,3}}"
_MONTH = (
    r"(?:Januar|Jänner|Februar|März|April|Mai|Juni|Juli|August|September|Oktober|November|Dezember|janvier|février|mars|avril|mai|juin|juillet|août|septembre|octobre|novembre|décembre|"
    r"enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|octubre|noviembre|diciembre|gennaio|febbraio|aprile|maggio|giugno|luglio|settembre|ottobre|novembre|dicembre|"
    r"janeiro|fevereiro|março|maio|junho|julho|setembro|outubro|novembro|dezembro|januari|februari|maart|mei|juni|juli|augustus|oktober|december)\b")
_DATE = rf"(?:\d{{1,2}}[./-]\d{{1,2}}[./-]\d{{2,4}}|\d{{1,2}}(?:\.|er|º)?[ ](?:de[ ])?{_MONTH}(?:[ ](?:de[ ])?\d{{4}})?)"

_TITLED = re.compile(
    rf"(?<![{_UP}{_LOW}'’-])(?:(?:Sehr geehrte[r]?[ ])?(?:Frau|Herrn?)|Madame|Monsieur|Mademoiselle|Mme|Mlle|Sra?\.|Srta\.|Señora?|Señorita|Don|Doña|Signora?|Sig\.(?:ra)?|Sig\.ra|Senhora?|Dona|Mevrouw|Mevr\.|Meneer|Dhr\.)"
    rf"[ ](?:(?:Dr|Prof|Dra|Dott|Dott\.ssa|Ing|Mag)\.?(?:[ ]med\.)?[ ]){{0,2}}({_NAME})"
    rf"|(?<![{_UP}{_LOW}'’-])(?:[Dd]ott\.(?:ssa)?|[Ii]ng\.|[Aa]vv\.|[Mm]aître|Me|[Dd]octeur|[Dd]octora?|[Dd]ottor(?:essa)?|[Dd]outora?|mevrouw|meneer|signora?|señora?|senhora?|madame|monsieur)[ ]({_W}(?:[ ]{_JOIN}{_W}){{1,3}})")
_NOT_AFTER_TITLE = re.compile(r"(?:(?:Präsident|Minister|Kanzler|Doktor|Professor|Direktor|Kolleg)[a-z]*|le|la|Président|Directeur|Directrice|Presidente|Director|Directora|Bovary|Quijote|Tussauds)\b")
_BORN = re.compile(
    rf"(?i:geboren(?:e|er)?(?:[ ]am)?|geb\.(?:[ ]am)?|Geburtsdatum|né(?:e|\(e\))?[ ]le|date de naissance|nacid[oa][ ]el|fecha de nacimiento|nat[oa][ ]il|data di nascita|nascid[oa][ ](?:em|a)|data de nascimento|geboortedatum|ngày sinh|sinh ngày|sinh)"
    rf"[ ]?[:：]?[ ]?({_DATE})(?!\d)")
_PHONE = re.compile(
    r"(?<![A-Za-z])(?i:tel|tél|telefon|téléphone|teléfono|telefono|telefone|móvil|movil|mobil|handy|portable|cellulare|telemóvel|celular|fax|telefoon|đt|sđt|điện thoại|di động)\.?(?:[ ]?(?:n[°ºr]\.?|nummer))?[ ]?[:：]?[ ]?"
    r"(\(?\+?\d(?:[ ./()-]{0,2}\d){7,13})(?!\d)")
_IDENTITY = [re.compile(p) for p in (
    r"(?<![A-Z0-9])((?:\d{8}|[XYZ]\d{7})[ -]?[A-HJ-NP-TV-Z])(?![A-Za-z0-9])",
    r"(?i:n[°ºo]\.?[ ](?:de[ ])?(?:sécu(?:rité sociale)?|SS)|sécurité sociale|NIR|numéro de sécurité sociale)[ ]?[:：]?[ ]?([12][ ]?\d{2}[ ]?\d{2}[ ]?\d[\dAB][ ]?\d{3}[ ]?\d{3}(?:[ ]?\d{2})?)(?!\d)",
    r"(?<![A-Z0-9])([A-Z]{6}\d{2}[A-EHLMPR-T]\d{2}[A-Z]\d{3}[A-Z])(?![A-Z0-9])",
    r"(?<!\d)(\d{3}\.\d{3}\.\d{3}-\d{2})(?!\d)",
    r"(?i:cccd|cmnd|căn cước(?: công dân)?|hộ chiếu|steuer-?(?:id|identifikationsnummer|nummer)|sozialversicherungsnummer|sv-?nummer|personalausweis(?:nummer)?|ausweisnummer|reisepass(?:nummer)?|passeport|pasaporte|passaporto|BSN|NIF|NIE|DNI|matrícula|numéro client|kundennummer|aktenzeichen)"
    r"(?:[ ]?(?:số|n[°ºr]\.?))?[ ]?[:：]?[ ]?((?=[A-Z0-9 /.-]*\d{4}|[A-Z0-9 /.-]*\d[ ]\d{3})[A-Z0-9][A-Z0-9 /.-]{5,20}[A-Z0-9])(?![A-Za-z0-9])",
)]
_POST = rf"(?:,?[ ]?\n?(?:[A-Z]{{1,2}}-)?\d{{4,5}}(?:[ ]?[A-Z]{{2}}(?![A-Za-z]))?[ ]{_W}(?:[ -]{_W}){{0,2}})"
_STREET = [re.compile(p) for p in (
    rf"(?<![{_UP}{_LOW}'’-])((?:[{_UP}][{_LOW}]+[ ]){{0,2}}(?:[{_UP}][{_LOW}]{{2,20}}(?:-[{_UP}]?[{_LOW}]{{1,20}}){{0,3}}-?(?:straße|strasse|str\.|weg|platz|allee|gasse|damm|straat|laan|plein|gracht)|(?!D(?:er|ie|as|em|en|ieser|iesem)[ ]|Ein|Mein|Unser|Ihr)[{_UP}][{_LOW}]+(?:-[{_UP}][{_LOW}]+){{0,2}}[ -](?:Straße|Strasse|Str\.|Weg|Platz|Allee|Gasse))[ ]\d{{1,4}}[ ]?[a-z]?(?![\w.]\d|\w){_POST}?)",
    rf"(?<![\w-])(\d{{1,4}}(?:[ ]?(?:bis|ter))?,?[ ](?:rue|avenue|av\.|boulevard|bd|place|impasse|allée|chemin|quai|route|cours|square|passage)[ ](?:(?:de[ ]la|de[ ]l['’]|du|des|de|d['’]|la|le|les)[ ]?){{0,2}}{_W}(?:[ -](?:(?:de|du|des|la|le|et)[ -])?{_W}){{0,3}}{_POST}?)",
    rf"(?<![{_UP}{_LOW}'’-])((?:Calle|C/|Avenida|Avda\.|Av\.|Plaza|Paseo|Camino|Carrer|Ronda|Via|Viale|Piazza|Corso|Vicolo|Largo|Rua|Travessa|Praça|Estrada|Alameda)[ ]?(?!Section|Appendix|Email|Page|Figure|Table|Version|Article|Clause|Port|Chapter|Method|Step|Internet|Web|API|Python|Node|Phase)(?:(?:de[ ]la|de[ ]los|de[ ]las|del|della|dei|delle|de|do|da|dos|das|di)[ ])?{_W}(?:[ ](?:(?:de|del|la|y|e|da|do)[ ])?{_W}){{0,3}},?[ ](?:n[°ºo]\.?[ ]?)?\d{{1,4}}(?:[ ]?[A-Z](?![A-Za-z]))?(?:,[ ]?\d{{1,2}}[°º][ ]?[A-Za-zÀ-ÿ]{{0,4}})?(?:[ -]*,?[ ]?\d{{4}}-\d{{3}}[ ]{_W})?{_POST}?)",
    rf"(?i:địa chỉ|nơi ở|thường trú)[ ]?[:：]?[ ]?(\d[^\n;]{{6,90}}?)(?=\.[ ](?i:đt|sđt|điện thoại|cccd|email)|\.?(?:\n|$)|;)",
)]
_VIETNAMESE_SURNAME = r"(?:Nguyễn|Trần|Lê|Phạm|Huỳnh|Hoàng|Phan|Vũ|Võ|Đặng|Bùi|Đỗ|Hồ|Ngô|Dương|Lý|Đinh|Trịnh|Đoàn|Lương|Mai|Tô|Trương|Đào|Hà|Cao|Châu|Tạ|Lâm|Thái|Kiều)"
_VIETNAMESE = re.compile(rf"(?<![{_UP}{_LOW}'’-])({_VIETNAMESE_SURNAME}(?:[ ][{_UP}][{_LOW}]*){{1,4}})(?![{_LOW}])")
_VIETNAMESE_MARK = re.compile(r"[ăđơưĂĐƠƯạ-ỹẠ-Ỹ]")
_VIETNAMESE_STREET = re.compile(r"(?:\d|(?i:đường|phố|phường|quận|chợ|cầu|trường|công ty))[ ]?$")


class EuropeanDetector:
    name = "european"

    def detect(self, text: str) -> list[TextSpan]:
        found: list[tuple[int, int, Category]] = []
        found += [(*m.span(m.lastindex), Category.PERSON) for m in _TITLED.finditer(text) if not _NOT_AFTER_TITLE.match(m.group(m.lastindex))]
        found += [(*m.span(1), Category.DATE) for m in _BORN.finditer(text)]
        found += [(*m.span(1), Category.PHONE) for m in _PHONE.finditer(text)]
        found += [(*m.span(1), Category.GOV_ID) for rule in _IDENTITY for m in rule.finditer(text)]
        found += [(*m.span(1), Category.ADDRESS) for rule in _STREET for m in rule.finditer(text)]
        if len(_VIETNAMESE_MARK.findall(text)) >= 3:
            found += [(*m.span(1), Category.PERSON) for m in _VIETNAMESE.finditer(text) if not _VIETNAMESE_STREET.search(text[max(0, m.start() - 12):m.start()])]
        return [TextSpan(start=a, end=b, text=text[a:b], category=c, confidence=0.88, sources=[Source.STRUCTURE], subtype="name_list" if c is Category.PERSON else None)
                for a, b, c in sorted(set(found), key=lambda f: f[:2])]
