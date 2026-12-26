"""Russian (Cyrillic) contract rules: dates, addresses, quoted company names,
Ф.И.О. labels, and the precision gate for Cyrillic NER output.

Bilingual EN/RU agreements repeat every fact in Russian. The English layers
cannot read those lines, and the multilingual NER model tags contract
vocabulary ("Стороны", "Новой компании", "МОВ") as names. This module adds
the deterministic recall the Russian half needs and the filter that keeps the
model's Cyrillic output to real names.
"""

from __future__ import annotations

import re

from redactor.detection.dates import classify_date
from redactor.models import Category, Source, TextSpan

_CYRILLIC_RE = re.compile(r"[А-Яа-яЁё]")

# --- dates -------------------------------------------------------------------

_MONTH = (
    r"(?:январ|феврал|март|апрел|ма[йяе]|июн|июл|август|сентябр|октябр|ноябр|декабр)"
    r"[а-яё]{0,3}"
)
_DATE_RE = re.compile(
    r"(?<![\w«])(?:«?\d{1,2}»?[ \t]+)?" + _MONTH
    + r"(?:[ \t]+месяца)?[ \t]+(?:19|20)\d{2}(?![\d])"
    r"(?:[ \t]*(?:года\b|году\b|г\.|г\b))?",
    re.IGNORECASE,
)

# --- addresses ---------------------------------------------------------------

# "находящимся по адресу: Россия, 117133, г. Москва, ул. Академика Варги д. 26Б"
_ADDRESS_CUE_RE = re.compile(
    r"(?i:\bпо[ \t]+адресу|\bадрес(?:[ \t]+[а-яё]+)?[ \t]*[:：]|\bместо[ \t]+нахождения|"
    r"\bместонахождени[ея])[ \t]*[:：]?[ \t]*"
    r"((?:[0-9А-ЯЁA-Z]|(?:г|гор|с|пос|дер|ул|обл)\.[ \t]*[А-ЯЁ]|город[ \t]+[А-ЯЁ])[^\n();«»\"“”]{4,200}?)"
    r"(?=[ \t]*[(«;]|[ \t]*\n|$)"
)
# Same shape without a cue: postal code, city, then a house number.
_ADDRESS_SHAPE_RE = re.compile(
    r"(?:(?:Россия|Российская[ \t]+Федерация|РФ),[ \t]*)?\d{6},[ \t]*(?:г\.[ \t]*|город[ \t]+)"
    r"[А-ЯЁ][^\n();«»]{2,150}?(?:\bд\.|\bдом)[ \t]*\d+[А-Яа-яЁё]?"
    r"(?:,?[ \t]*(?:корп\.|стр\.|кв\.|оф\.|офис|пом\.)[ \t]*\d+[А-Яа-яЁё]?)*"
)
# Without the postal code a street has to be named: "г. Казань, ул. Баумана, д. 40, кв. 154".
_STREET_SHAPE_RE = re.compile(
    r"(?:(?:г\.|гор\.|город|пос\.|с\.)[ \t]*[А-ЯЁ][А-Яа-яЁё-]+(?:[ \t]+[А-ЯЁ][а-яё-]+)?,[ \t]*)?"
    r"(?:ул\.|улица|пр-т|просп\.|проспект|пер\.|переулок|наб\.|набережная|ш\.|шоссе|бул\.|бульвар|пл\.|площадь)[ \t]*"
    r"(?:\d{1,3}(?:-?(?:й|я|ая|го))?[ \t]+)?[А-ЯЁ][А-Яа-яЁё. -]{1,40}?,?[ \t]*(?:\bд\.|\bдом)[ \t]*\d+[А-Яа-яЁё]?(?:/\d+)?"
    r"(?:,?[ \t]*(?:корп\.|стр\.|кв\.|квартира|оф\.|офис|пом\.)[ \t]*\d+[А-Яа-яЁё]?)*"
)
_BIRTH_RE = re.compile(
    r"(?i:рожд[а-яё]*|родил[а-яё]*)[^\n\d]{0,14}(\d{1,2}[./]\d{1,2}[./](?:19|20)\d{2})(?!\d)"
    r"|(?<!\d)(\d{1,2}[./]\d{1,2}[./](?:19|20)\d{2})(?=[ \t]*(?:г\.?[ \t]*р\.|года[ \t]+рождения))")
_ADDRESS_TAIL_RE = re.compile(r"(?i)(?:,[ \t]*(?:головной|главный|центральный)[ \t]+офис)?[ \t,.]*$")

# --- organizations ------------------------------------------------------------

_ORG_FORM = (
    r"(?:ООО|ОАО|ЗАО|ПАО|НАО|АО|ИП|ГУП|МУП|ФГУП|НКО|АНО|"
    r"(?i:компани|корпораци|обществ|автозавод|завод|фабрик|фирм|групп|банк|фонд|холдинг|концерн)[а-яё]*)"
)
_QUOTED_AFTER_FORM_RE = re.compile(_ORG_FORM + r"(?:[ \t]+|[ \t]*\n[ \t]*)«([^«»\n]{2,80})»")
# «Киа Моторc Корпорейшэн» (Kia Motors Corporation): the English name is the
# legal entity, so the quoted Russian name is the same company.
_QUOTED_WITH_LATIN_ORG_RE = re.compile(
    r"«([^«»\n]{2,80})»[ \t]*\([ \t]*[A-Z][^()\n]{0,80}?"
    r"(?:Corporation|Corp|Company|Co|Ltd|Limited|LLC|Inc|Group|GmbH|AG|PLC|Holdings)\.?[ \t]*\)"
)
_ORG_WORD_RE = re.compile(
    r"(?i)(?:\bООО\b|\bОАО\b|\bЗАО\b|\bПАО\b|\bАО\b|лтд|лимитед|корпорейш|корпораци|групп|холдинг|банк\b|инк\b)"
)

# A defined short name in parentheses: («КМК»), («СоКиа»).
_DEFINED_ALIAS_RE = re.compile(r"\([ \t]*«([^«»\n]{2,40})»[ \t]*\)")

# --- people ------------------------------------------------------------------

_LATIN_NAME = r"[A-Z][a-z'-]+(?:[ \t]+[A-Z]\.)*(?:[ \t]+[A-Z][a-z'-]+){1,2}"
_CYR_NAME = (
    r"[А-ЯЁ][а-яё-]+(?:[ \t]+[А-ЯЁ][а-яё-]+){1,2}"
    r"|[А-ЯЁ][а-яё-]+[ \t]+[А-ЯЁ]\.[ \t]*[А-ЯЁ]\."
)
_FIO_RE = re.compile(
    r"Ф\.?[ \t]*И\.?[ \t]*О\.?[ \t]*[:：]?[ \t_]*(" + _LATIN_NAME + "|" + _CYR_NAME + r")"
)

_CAP = r"[А-ЯЁ][а-яё]+(?:-[А-ЯЁ][а-яё]+)?"
_GAP = r"(?:[ \t]+|[ \t]*\n[ \t]*)"
_PATRONYMIC = r"[А-ЯЁ][а-яё]+(?:(?:ович|евич|ьич|инич|кузьмич)(?:а|у|ем|ом|е)?|(?:овн|евн|ичн|иничн)(?:а|ы|е|у|ой))"
# "Тамара Ильинична Кречетова", "Ветлугина Аркадия Семёновича".
_PATRONYMIC_NAME_RE = re.compile(
    rf"(?<![А-Яа-яЁё-])(?:{_CAP}{_GAP}{_CAP}{_GAP}{_PATRONYMIC}|{_CAP}{_GAP}{_PATRONYMIC}(?:{_GAP}{_CAP})?)(?![а-яё-])")
# "Лебяжьева О. П.", "О. П. Лебяжьева".
_INITIALS_NAME_RE = re.compile(
    rf"(?<![А-Яа-яЁё.-])(?:{_CAP}[ \t]+[А-ЯЁ]\.[ \t]?[А-ЯЁ]\.|[А-ЯЁ]\.[ \t]?[А-ЯЁ]\.[ \t]?{_CAP})(?![а-яё])")
_MALE = (
    "Аслан Артур Рустем Равиль Рафаэль Фарид Фарит Шамиль Салават Наиль Радик Ринат Эмиль Эльдар Заур Тагир Ибрагим Али Умар Хасан Хусейн Ислам Рамзан Анвар Бахтияр Нурлан Ержан Серик Арман Ашот Армен Гагик Самвел Гарик Левон Нодар Зураб Резо Тенгиз Гоча "
    "Мстислав Ростислав Родион Герман Клим Захар Игнат Демьян Добрыня Елисей Ефим Емельян Иннокентий Ипполит Лука Макарий Назар Остап Прохор Радий Савва Северин Тихон Трофим Устин Харитон Эрнест Юлиан Аристарх Валерьян Вениамин Викентий Гавриил Гордей Казимир "
    "Александр Алексей Анатолий Андрей Антон Аркадий Арсений Артём Артем Артур Богдан Борис Вадим Валентин Валерий Василий "
    "Виктор Виталий Владимир Владислав Всеволод Вячеслав Геннадий Георгий Глеб Григорий Даниил Данила Денис Дмитрий Евгений "
    "Егор Иван Игорь Илья Кирилл Константин Лев Леонид Макар Максим Марк Матвей Мирон Михаил Никита Николай Олег Павел Пётр "
    "Петр Платон Роман Руслан Савелий Святослав Семён Семен Сергей Станислав Степан Тарас Тимофей Тимур Фёдор Федор Филипп "
    "Эдуард Юрий Яков Ярослав Айдар Азат Ахмед Булат Вахтанг Гиви Давид Ильдар Ильнур Искандер Камиль Магомед Марат Мурат Рамиль Ренат Ринат Рустам Рустем Тагир Шамиль Эльдар Арман Арсен Армен Ашот Гурген Нурлан Ерлан Азамат Алмаз Демьян Ефим Захар Игнат Клим Лука Назар Остап Прохор Родион Рудольф Герман Эмиль").split()
_FEMALE = (
    "Алия Алсу Гульназ Гюзель Диляра Эльза Эльнара Рамиля Фарида Флюра Наиля Лилия Лия Майя Маргарита Марфа Матрёна Милена Мирослава Моника Муза Нелли Нонна Прасковья Пелагея Роза Розалия Руфина Серафима Снежана Стелла Таисия Таисья Фаина Фатима Фёкла Элеонора Эмилия Эмма Эсфирь "
    "Юлиана Ядвига Аделина Аида Аксинья Ариадна Ассоль Божена Василина Венера Виолетта Влада Владислава Глафира Гюльнара Дана Доминика Евдокия Евфросиния Есения Злата Иветта Изабелла Инга Иоланта Каролина Кристина Лада Леся Лукерья Мавра Мадлена Марианна Марьяна Мелания Мирра Надия Олеся Паулина "
    "Агата Александра Алёна Алена Алина Алиса Алла Анастасия Ангелина Анна Антонина Валентина Валерия Варвара Василиса Вера "
    "Вероника Виктория Галина Дарья Диана Ева Евгения Екатерина Елена Елизавета Жанна Зинаида Зоя Инна Ирина Карина Кира "
    "Клавдия Кристина Ксения Лариса Лидия Любовь Людмила Маргарита Марина Мария Милана Надежда Наталья Наталия Нина Оксана "
    "Айгуль Альбина Альфия Гульнара Гузель Динара Зарина Зульфия Лейла Лиана Мадина Нино Рената Сабина Сауле Тамила Эльвира Эльмира Амина Аида Анжела Анжелика Арина Божена Влада Гаянэ Доминика Есения Злата Инга Лада Лена Лия Майя Марианна Марта Мирослава Нелли Нонна Олеся Рада Роза Снежана Стелла Эвелина Эмма Юлиана Ярослава "
    "Ольга Полина Раиса Регина Римма Светлана София Софья Тамара Татьяна Ульяна Элина Юлия Яна").split()


def _given_forms(name: str) -> str:
    if name in ("Лев", "Павел", "Любовь"):
        return {"Лев": "(?:Лев|Льв(?:а|у|ом|е))", "Павел": "(?:Павел|Павл(?:а|у|ом|е))", "Любовь": "Любовь(?:ю|и)?"}[name]
    if name[-1] in "ая":
        return name[:-1] + r"(?:а|я|ы|и|е|у|ю|ой|ей|ёй|ою|ею|ии|ию|ией)"
    if name[-1] in "йь":
        return name[:-1] + r"(?:й|ь|я|ю|ем|е|и)"
    return name + r"(?:а|у|ом|е)?"


_GIVEN = "(?:" + "|".join(_given_forms(n) for n in sorted(_MALE + _FEMALE, key=len, reverse=True)) + ")"
# Column headings that follow "ФИО" in a table.
_HEADING_WORD = "(?:Телефон|Адрес|Должность|Подпись|Дата|Почта|Паспорт|Отдел|Организация|Сумма)"
_HEADING_WORD_RE = re.compile(_HEADING_WORD)
# "Вчера Иван Мороз пришёл": the first word opens the sentence, the surname comes after.
_OPENER = (
    "(?:[А-ЯЁ][а-яё]+(?:ать|ить|еть|ять|уть|ться)|(?!Натали|Джамали)[А-ЯЁ][а-яё]+(?:али|или|ели|яли)|Без|От|Около|Кроме|Ради|Вместо|Согласно|Через|Между|Под|Над|Про|Со|Из|Об|За|По|У|К|О|С|В|И|А|Скажи|Скажите|Передай|Передайте|Позвони|Позвоните|Напиши|Напишите|Забери|Заберите|Встреть|Встретьте|Попроси|Попросите|Спроси|Спросите|Отдай|Отдайте|Привези|Отвези|Поздравь|Поздравляем|Жду|Ждём|Люблю|Написал|Позвонил|Передал|Сказал|Ответил|Приехал|Пришёл|Пришел|Попросил|Вчера|Сегодня|Завтра|Позавчера|Послезавтра|Потом|Затем|Когда|Если|Также|Тоже|Однако|Здесь|Там|Тут|Теперь|Тогда|Сейчас|Недавно|Скоро|Утром|Вечером|Днём|Днем|Ночью|"
    "Наш|Наша|Ваш|Ваша|Мой|Моя|Твой|Твоя|Его|Их|Этот|Эта|Это|Тот|Наконец|Кстати|Может|Возможно|Видимо|Конечно|Пока|Уже|Ещё|Еще|Только|Даже|Именно|Поэтому|Потому|Хотя|Чтобы|"
    "Что|Как|Где|Кто|Почему|Зачем|Пусть|Дорогой|Дорогая|Уважаемый|Уважаемая|Привет|Здравствуйте|Спасибо|Господин|Госпожа|Гражданин|Гражданка|Сам|Сама|Но|Для|При|Перед|После|"
    "Понедельник|Вторник|Среда|Четверг|Пятница|Суббота|Воскресенье)")
# A common given name beside a surname, in either order and any case.
_GIVEN_NAME_RE = re.compile(
    rf"(?<![А-Яа-яЁё-])(?:{_GIVEN}{_GAP}({_CAP})|(?!{_HEADING_WORD}|{_OPENER}(?![а-яё]))({_CAP}){_GAP}{_GIVEN})(?![А-Яа-яЁё-])")
_SURNAME_SHAPE_RE = re.compile(
    r"(?:ов|ев|ёв|ин|ын|ский|цкий|ской|ской|их|ых|ко|ук|юк|ич|ян|дзе|швили|ый|ий|ой|ец|ак|як|ник)"
    r"(?:а|я|у|ю|ым|им|ом|ем|е|ой|ей|ого|его|ому|ему|ая|ую)?$|(?:ск|цк|зёрск|зерск)(?:ий|ая|ого|ому|им|ом|ой|ую)$|[а-яё]{3,}$")
# A surname alone, where something only a person does stands beside it: "Гордеев не придёт".
_LONE = r"[А-ЯЁ][а-яё]{2,}(?:ов|ев|ёв|ин|ын|ский|цкий|ская|цкая|енко)"
_DOES = (r"(?:сказал|сообщил|ответил|спросил|попросил|подписал|заявил|пояснил|указал|согласил|отказал|обратил|позвонил|написал|"
         r"пришёл|пришел|пришла|придёт|придет|приедет|приехал|уехал|уволил|работает|проживает|живёт|живет|считает|утверждает|просит)")
_LONE_SURNAME_RE = re.compile(
    rf"(?<![А-Яа-яЁё«-])(?:({_LONE}а?)(?=[ \t]+(?:не[ \t]+|уже[ \t]+|также[ \t]+)?{_DOES}(?:а|и|ся|ась|ись)?(?![А-Яа-яЁё]))"
    rf"|(?:[Пп]озвоните|[Пп]ередайте|[Сс]ообщите|[Нн]апишите|[Оо]тветьте)[ \t]+({_LONE}(?:у|ой))"
    rf"|(?:подписали|согласовали|присутствовали)[ \t]+({_LONE}а?)(?=[ \t]+и[ \t]+{_LONE}))(?![А-Яа-яЁё-])")
_AND_LONE_RE = re.compile(rf"[ \t]+и[ \t]+({_LONE}а?)(?![А-Яа-яЁё-])")
_NOT_LONE_RE = re.compile(
    r"(?i)(?:господин|гражданин|магазин|термин|хозяин|россиянин|армянин|грузин|татарин|крестьянин|берлин|пекин|харбин|"
    r"ростов|саратов|псков|киев|азов|тамбов|серпухов|покров|остров|договор|основ|условие|услов|петербургский|московский|российский|"
    r"городской|районный|верховный|арбитражный|банковский|городская|российская|московская|медицинская)")
_SURNAME_ENDING_RE = re.compile(r"(?:ого|его|ому|ему|ым|им|ом|ем|ий|ый|ой|ей|ая|ую|а|я|у|ю|е|ы|и)$")

# --- sums and numbers ---------------------------------------------------------

_AMOUNT_RE = re.compile(
    r"(?<![\d.,])\d{1,3}(?:(?:[ \u00a0\u202f.]\d{3})+|\d*)(?:,\d{1,2})?[ \t\u00a0]*(?:\([^()\n]{3,90}\)[ \t]*)?"
    r"(?:(?:тыс|млн|млрд)\.?[ \t]*)?(?:руб(?:л(?:ь|я|ей|ях|ями))?(?![а-яё])\.?|₽|долл(?:ар(?:а|ов)?)?(?![а-яё])\.?(?:[ \t]+США)?|евро(?![а-яё]))")
_PHONE_RE = re.compile(r"(?<![\d+])(?:\+7|8)[ \t-]?\(?\d{3,4}\)?[ \t-]?\d{2,3}[ \t-]?\d{2}[ \t-]?\d{2}(?!\d)")
_TAX_ID_RE = re.compile(r"(?<![А-Яа-яЁё])(?:ИНН|КПП|ОГРН(?:ИП)?|ОКПО)(?:/КПП)?[ \t]*[:：№]?[ \t]*(\d{8,15}(?:/\d{9})?)(?!\d)")
_PASSPORT_RE = re.compile(
    r"(?i:паспорт[а-яё]*)[ \t]*[:：]?[ \t]*(?:(?i:гражданина[ \t]+РФ|РФ)[ \t]*)?(?:(?i:серия|сер\.)[ \t]*)?"
    r"(\d{2}[ \t]?\d{2}[ \t,]*(?:(?i:номер|№|N)[ \t]*)?\d{6})(?!\d)")
_ACCOUNT_RE = re.compile(
    r"(?i:р/с|к/с|расч[её]тный[ \t]+сч[её]т|корр?\.?[ \t]*сч[её]т|сч[её]т|БИК)[ \t]*[:：№]?[ \t]*(\d{9}(?:\d{11})?)(?!\d)")

# --- precision gate for Cyrillic NER ------------------------------------------

# Contract vocabulary stems; a token is noise when it is stem + a case ending.
_RU_STOP_STEMS = (
    "сторон", "договор", "соглашени", "контракт", "меморандум", "взаимопонимани",
    "компани", "график", "исполнени", "приложени", "стать", "пункт", "раздел",
    "глав", "английск", "русск", "российск", "корейск", "головн", "создани",
    "нов", "момент", "настоящ", "данн", "вышесказанн", "подтверждени", "проч",
    "цен", "передач", "агент", "агентск", "дистрибьютор", "дистрибьюторск",
    "покупател", "продавц", "продав", "арендатор", "арендодател", "заказчик",
    "исполнител", "подрядчик", "поставщик", "работник", "работодател",
    "директор", "президент", "генеральн", "председател", "заместител",
    "должност", "подпис", "дат", "адрес", "город", "улиц", "республик",
    "федераци", "правительств", "министерств", "основн", "принцип",
    "расторжени", "активов", "актив", "купли", "продаж", "управлени",
    "уведомлени", "обязательств", "ответственност", "гаранти", "сделк",
    "услови", "определени", "цел", "решени", "уполномоченн", "представител",
    "общ", "лиц", "юридическ", "физическ", "учредител", "участник",
)
_RU_ENDINGS = (
    "", "а", "я", "ы", "и", "у", "ю", "е", "о", "ой", "ей", "ом", "ем", "ам", "ям",
    "ами", "ями", "ах", "ях", "ов", "ев", "ий", "ый", "ая", "яя", "ое", "ее", "ые",
    "ие", "ых", "их", "ым", "им", "ыми", "ими", "ого", "его", "ому", "ему", "ую",
    "юю", "ия", "ии", "ию", "ией", "ием", "иям", "иями", "иях", "ь", "ью",
)
_RU_STOP_RE = re.compile(
    r"^(?:" + "|".join(sorted(_RU_STOP_STEMS, key=len, reverse=True)) + r")"
    r"(?:" + "|".join(sorted(_RU_ENDINGS, key=len, reverse=True)) + r")$"
)
# Document and statute acronyms, not parties.
_RU_DOC_ACRONYMS = frozenset(
    "МОВ США РФ ЦКД СКД НДС ИНН КПП ОГРН БИК ЕС ООН СНГ ГК УК НК ТК АПК ГПК "
    "МСФО РСБУ ЦБ МВД ФНС ЕГРЮЛ ООО АО ЗАО ОАО ПАО МОУ".split()
)
_CONNECTORS = frozenset({"и", "де", "фон", "ван", "&"})


def has_cyrillic(text: str) -> bool:
    return bool(_CYRILLIC_RE.search(text))


def keep_cyrillic_entity(surface: str, category: Category) -> bool:
    """True when a Cyrillic NER span looks like a real name, not contract text."""
    if "\n" in surface or ":" in surface or "\f" in surface:
        return False
    tokens = [t.strip(".,;«»\"()") for t in surface.split()]
    tokens = [t for t in tokens if t]
    if not tokens:
        return False
    for token in tokens:
        if token in _CONNECTORS:
            continue
        if not token[0].isupper():
            return False
        if _RU_STOP_RE.match(token.casefold()):
            return False
    if all(t in _RU_DOC_ACRONYMS for t in tokens):
        return False
    # A single long ALL-CAPS word is a heading ("ВЗАИМОПОНИМАНИИ").
    if len(tokens) == 1 and tokens[0].isupper() and len(tokens[0]) > 6:
        return False
    return True


def cyrillic_category(surface: str, category: Category) -> Category:
    """A legal-form word makes the span a company even if NER said person."""
    return Category.ORG if _ORG_WORD_RE.search(surface) else category


def _span(text: str, start: int, end: int, category: Category, confidence: float) -> TextSpan:
    return TextSpan(start=start, end=end, text=text[start:end], category=category,
                    confidence=confidence, sources=[Source.REGEX])


class RussianDetector:
    name = "russian"

    def detect(self, text: str) -> list[TextSpan]:
        if not has_cyrillic(text):
            return []
        out: list[TextSpan] = []

        for m in _DATE_RE.finditer(text):
            start, end = m.span()
            if text[start] == "«":
                start += 1
            out.append(_span(text, start, end, classify_date(text, start, end), 0.95))

        for m in _BIRTH_RE.finditer(text):
            out.append(_span(text, *m.span(1 if m.group(1) else 2), Category.DATE, 0.95))

        for pattern in (_ADDRESS_CUE_RE, _ADDRESS_SHAPE_RE, _STREET_SHAPE_RE):
            for m in pattern.finditer(text):
                start, end = m.span(1) if pattern.groups else m.span()
                raw = text[start:end]
                raw = raw[: _ADDRESS_TAIL_RE.search(raw).start()]
                end = start + len(raw)
                if len(raw) < 8 or not re.search(r"\d", raw) or "\f" in raw:
                    continue
                out.append(_span(text, start, end, Category.ADDRESS, 0.9))

        for pattern in (_QUOTED_AFTER_FORM_RE, _QUOTED_WITH_LATIN_ORG_RE):
            for m in pattern.finditer(text):
                start, end = m.span(1)
                name = text[start:end].strip()
                if not name or not name[0].isupper() or "\f" in name:
                    continue
                out.append(_span(text, start, start + len(name), Category.ORG, 0.9))

        for m in _DEFINED_ALIAS_RE.finditer(text):
            start, end = m.span(1)
            alias = text[start:end]
            # Only coined short names: an initialism ("КМК") or a word with an
            # inner capital ("СоКиа"). Places and roles («Россия», «Сторона»)
            # are ordinary capitalized words.
            coined = (alias.isupper() and alias.isalpha() and 2 <= len(alias) <= 6) or (
                alias.isalpha() and any(ch.isupper() for ch in alias[1:])
            )
            if not coined or not has_cyrillic(alias) or not keep_cyrillic_entity(alias, Category.ORG):
                continue
            out.append(TextSpan(start=start, end=end, text=alias, category=Category.ORG,
                                confidence=0.85, sources=[Source.STRUCTURE]))

        for pattern, category in ((_TAX_ID_RE, Category.GOV_ID), (_PASSPORT_RE, Category.GOV_ID),
                                  (_ACCOUNT_RE, Category.BANK)):
            out.extend(_span(text, *m.span(1), category, 0.95) for m in pattern.finditer(text))
        out.extend(_span(text, *m.span(), Category.AMOUNT, 0.95) for m in _AMOUNT_RE.finditer(text))
        out.extend(_span(text, *m.span(), Category.PHONE, 0.95) for m in _PHONE_RE.finditer(text)
                   if len(re.sub(r"\D", "", m.group())) == 11)

        # Two, two and six digits: a passport's series and number, with or without the word.
        out.extend(_span(text, *m.span(), Category.GOV_ID, 0.9)
                   for m in re.finditer(r"(?<![\d№+-])\d{2} \d{2} \d{6}(?![\d-]| \d)", text))

        for m in _FIO_RE.finditer(text):
            start, end = m.span(1)
            if _HEADING_WORD_RE.match(m.group(1)):
                continue
            out.append(_span(text, start, end, Category.PERSON, 0.9))
        out.extend(self._people(text))
        return out

    def _people(self, text: str) -> list[TextSpan]:
        found: list[tuple[int, int, str]] = []
        for pattern in (_PATRONYMIC_NAME_RE, _INITIALS_NAME_RE, _GIVEN_NAME_RE):
            for m in pattern.finditer(text):
                start, end = m.span()
                words = [w for w in re.findall(r"[А-ЯЁ][а-яё-]+", m.group())]
                # A capitalised contract word opening the sentence is not the surname.
                if pattern is _PATRONYMIC_NAME_RE and _RU_STOP_RE.match(words[0].casefold()):
                    start += m.group().index(words[1])
                    words = words[1:]
                if any(_RU_STOP_RE.match(w.casefold()) for w in words):
                    continue
                if pattern is _GIVEN_NAME_RE:
                    surname = m.group(1) or m.group(2)
                    if not _SURNAME_SHAPE_RE.search(surname):
                        continue
                elif pattern is _INITIALS_NAME_RE:
                    surname = words[0]
                else:
                    rest = [w for w in words if not re.fullmatch(_PATRONYMIC, w) and not re.fullmatch(_GIVEN, w)]
                    surname = rest[0] if rest else ""
                found.append((start, end, surname))
        for m in _LONE_SURNAME_RE.finditer(text):
            pair = [(m.span(m.lastindex), m.group(m.lastindex))]
            if m.group(3) and (second := _AND_LONE_RE.match(text, m.end())):
                pair.append((second.span(1), second.group(1)))
            found += [(*at, surname) for at, surname in pair
                      if not _NOT_LONE_RE.match(surname) and not _RU_STOP_RE.match(surname.casefold())]
        out = [_span(text, a, b, Category.PERSON, 0.9) for a, b, _ in found]
        # Russian surnames decline: "Заозёрский" is also "Заозёрскому".
        stems = {_SURNAME_ENDING_RE.sub("", name) for _, _, name in found if len(name) >= 5}
        for stem in stems:
            if len(stem) < 4:
                continue
            ending = r"(?:ого|его|ому|ему|ым|им|ом|ем|ий|ый|ой|ей|ая|ую|а|я|у|ю|е|ы|и)?"
            for m in re.finditer(rf"(?<![А-Яа-яЁё-]){re.escape(stem)}{ending}(?![А-Яа-яЁё-])", text):
                if not any(a <= m.start() and m.end() <= b for a, b, _ in found):
                    out.append(_span(text, *m.span(), Category.PERSON, 0.85))
        return out
