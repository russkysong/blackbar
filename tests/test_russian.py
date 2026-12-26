"""Russian (Cyrillic) contract text: dates, addresses, names, and precision.

Bilingual EN/RU memoranda put the Russian translation right under each
English clause. The Russian half must redact the same facts as the English
half, without turning contract vocabulary ("Стороны", "Новой компании")
into names.
"""

import pytest

from redactor.detection.dates import classify_date
from redactor.detection.engine import HybridDetector
from redactor.detection.russian import RussianDetector, keep_cyrillic_entity
from redactor.models import Category


def _detect(text):
    return HybridDetector([RussianDetector()]).detect(text)


def _texts(spans, *categories):
    return [s.text for s in spans if s.category in categories]


DATES = (
    "слова с заглавной буквы, заключенного в 1 марта 2007 г. («Дистрибьюторский договор»).\n"
    "КМК расторгнет действующий договор в конце февраля 2009 г., при этом СОК не будет.\n"
    "и не позднее конца октября 2008 года, СОК приступит к учреждению.\n"
    "с декабря месяца 2008 года.\n"
    "Дата рождения: 05.11.1974\n"
)


def test_russian_calendar_dates_are_found():
    found = _texts(_detect(DATES), Category.DATE, Category.DATE_OPERATIVE)
    assert "1 марта 2007 г." in found
    assert "февраля 2009 г." in found
    assert "октября 2008 года" in found
    assert "декабря месяца 2008 года" in found


def test_russian_date_cues_classify():
    text = "КМК расторгнет договор в конце февраля 2009 г."
    start = text.index("февраля")
    assert classify_date(text, start, len(text)) is Category.DATE_OPERATIVE
    text = "Дата рождения: 5 ноября 1974 г."
    start = text.index("5 ноября")
    assert classify_date(text, start, len(text)) is Category.DATE


ADDRESSES = (
    "«СоКиа Лтд.» (SoKia Ltd.), юридическим лицом, находящимся по адресу: Россия, 117133, "
    "г. Москва, ул. Академика Варги д. 26Б («СоКиа») вместе с Группой СОК (SOK Group), "
    "находящимся по адресу: Россия, 443068, г. Самара, ул. Мичурина 98 («СОК»)\n"
    "находящейся по адресу: Корея, г. Сеул, Сочо-гу, Янгдже-донг 231, Головной офис («КМК»)\n"
    "Адрес доставки: 190000, г. Санкт-Петербург, Невский пр-т, д. 28, кв. 5\n"
)


def test_russian_addresses_are_found_whole():
    found = _texts(_detect(ADDRESSES), Category.ADDRESS)
    assert "Россия, 117133, г. Москва, ул. Академика Варги д. 26Б" in found
    assert "Россия, 443068, г. Самара, ул. Мичурина 98" in found
    assert any(a.startswith("Корея, г. Сеул, Сочо-гу, Янгдже-донг 231") for a in found), found
    assert not any("Головной офис" in a or "«" in a for a in found), found
    assert any("Невский пр-т, д. 28, кв. 5" in a for a in found), found


def test_quoted_russian_company_names_are_orgs():
    text = (
        "«Киа Моторc Корпорейшэн» (Kia Motors Corporation), компанией, учрежденной\n"
        "СОК обеспечит переуступку прав по соглашению с автозаводом «Иж-Авто» в отношение линии.\n"
        "ООО «Ромашка» и АО «Северсталь» подписали.\n"
    )
    orgs = _texts(_detect(text), Category.ORG)
    assert "Киа Моторc Корпорейшэн" in orgs
    assert "Иж-Авто" in orgs
    assert "Ромашка" in orgs
    assert "Северсталь" in orgs


def test_fio_label_names_a_person_without_the_label():
    text = "Name / Ф.И.О.:_Vadim V. Perfiliev\nФ.И.О.: Иванов Иван Иванович\n"
    people = _texts(_detect(text), Category.PERSON)
    assert "Vadim V. Perfiliev" in people
    assert "Иванов Иван Иванович" in people
    assert not any("Ф.И.О" in p for p in people)


@pytest.mark.parametrize("surface", [
    "Стороны", "Сторон", "Сторона", "МОВ", "США", "ЦКД", "РФ",
    "Новой компании", "Агентского договора", "Дистрибьюторского договора",
    "Договора купли-продажи", "График Исполнения", "Английская",
    "ВЗАИМОПОНИМАНИИ", "Головной", "Создание Новой", "На момент",
    "СОК в самые кратчайшие", "КМК в управлении Новой компанией",
    "MEMORANDUM OF UNDERSTANDING\n\t\n\tМеморандум",
])
def test_contract_vocabulary_is_not_a_name(surface):
    assert not keep_cyrillic_entity(surface, Category.ORG)
    assert not keep_cyrillic_entity(surface, Category.PERSON)


@pytest.mark.parametrize("surface", ["КМК", "СоКиа", "СОК", "СоКиа Лтд", "Иванов Иван Иванович", "Группой СОК"])
def test_real_cyrillic_names_are_kept(surface):
    assert keep_cyrillic_entity(surface, Category.ORG) or keep_cyrillic_entity(surface, Category.PERSON)


def test_defined_russian_short_names_propagate():
    text = (
        "Головной офис («КМК»), ул. Мичурина 98 («СОК»), Россия («Россия»), «Сторона» («Сторона»).\n"
        "КМК окажет поддержку, а СОК и CОК не будут. Россия и Сторона.\n"
    )
    spans = _detect(text)
    orgs = [s.text for s in spans if s.category is Category.ORG]
    assert orgs.count("КМК") == 2
    # "CОК" is written with a Latin C and still matches.
    assert orgs.count("СОК") + orgs.count("CОК") == 3
    assert "Россия" not in orgs and "Сторона" not in orgs
