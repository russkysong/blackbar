"""Court papers, hospital letters, minutes, counselling notes and family chats."""

from __future__ import annotations

import re

from redactor.detection.first_names import _ALSO_SOMETHING_ELSE
from redactor.detection.latin_names import _known
from redactor.detection.russian import _GIVEN
from redactor.models import Category, Source, TextSpan

_NOT_CAPS_NAME = r"(?!AND\b|OR\b|OF\b|THE\b|V\b|VS\b|IN\b|AT\b|FOR\b|TO\b|IS\b|WAS\b|JUSTICE\b|PRESIDENT\b|SPEAKER\b|CHAIR|MEN\b|WHO\b|WORD\b|EXCEL\b|OFFICE\b|WINDOWS\b|SQL\b|SITE\b|PLAN\b|UNIVERSE\b|WORLD\b|CHAPEL\b)"
_CAPS = rf"{_NOT_CAPS_NAME}[A-Z][A-Z'’-]+"
_KIN_JA = r"(?:夫|妻|父|母|長男|長女|次男|次女|三男|三女|兄|弟|姉|妹|祖父|祖母|孫|息子|娘|叔父|叔母|内縁)"
_PEOPLE: tuple[re.Pattern[str], ...] = (
    # "MS TAMSIN ORWELL (Claimant)"
    re.compile(rf"(?<![A-Za-z])(?:MR|MRS)\.?[ ]((?:{_CAPS}|[A-Z]\.)(?:[ ](?:{_CAPS}|[A-Z]\.?(?![A-Za-z]))){{0,3}})(?![a-z])"),
    re.compile(rf"(?<![A-Za-z])(?:MS|MISS|DR|PROF|SIR|DAME|LADY|LORD)\.?[ ]((?:{_CAPS}|[A-Z]\.)(?:[ ](?:{_CAPS}|[A-Z]\.?(?![A-Za-z]))){{1,3}})(?![a-z])"),
    # "NOK: husband Des, 07700 900318"
    re.compile(r"(?<![A-Za-z])(?i:husband|wife|partner|mother|father|son|daughter|brother|sister|mum|dad|carer|niece|nephew|friend|neighbou?r|nok|next of kin)[:,]?[ ](?!(?:Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day|NOK|GP)([A-Z][a-z]{2,14})(?=,?[ ]\(?(?:\+|0)\d)"),
    # "Surname Orwell First name Tamsin", on one line
    re.compile(r"(?:Surname|Family name|Last name)[ ]?:?[ ]((?!First|Given|Fore|Middle|Name)[A-Z][A-Za-z'’-]+)(?=[ ]+(?:First|Given|Fore|Middle)[ ]?names?)"),
    re.compile(r"(?:First|Given|Fore)[ ]?names?[ ]?:?[ ]((?!Last|Middle|Sur|Family|Date|Address|Age|Name)[A-Z][A-Za-z'’-]+)(?=[ ]+(?:Surname|Family|Last|Middle|DOB|Date|Sex|Gender|Address|Tel|Phone)|[ ]*(?:\n|$))"),
    re.compile(r"Фамилия[ ]?:?[ ]((?!Имя|Отчеств|Инициал)[А-ЯЁ][а-яё]+(?:-[А-ЯЁ][а-яё]+)?)(?=[ ]+(?:Имя|И\.)|[ ]*(?:\n|$))"),
    re.compile(r"(?<![А-Яа-яё])Имя[ ]?:?[ ]((?!Отчеств|Фамили|Пользоват|Файл|Домен|Сервер|Компани|Организац)[А-ЯЁ][а-яё]+)(?=[ ]+(?:Отчество|Фамилия|О\.|Пол|Дата)|[ ]*(?:\n|$))"),
    # "모(산미령)", "KP：長男（凪）"
    re.compile(r"(?<![가-힣])(?:모|부|처|남편|아내|배우자|아들|딸|형|누나|언니|오빠|동생|조모|조부|외조모|외조부|이모|고모|삼촌|보호자)[ ]?\(((?!사망|동거|별거|이혼|무직|직장|불명|없음|미상|연락|친권|주양육)[가-힣]{3,4})\)"),
    re.compile(rf"{_KIN_JA}[ 　]?[（(]((?!同居|別居|死亡|故人|済|不明|有|無|離婚|未成年|高校|大学|会社|無職|他界|扶養|死別|同伴|続柄|本人|同行)[一-龯々ぁ-んァ-ヶー]{{1,6}})(?:さん)?[)）]"),
    # "표 아 린 (表雅潾)": the Chinese spelling after the name on its form line
    re.compile(r"(?:성[ ]*명|이름|본인|원고|피고|망|고)[ ]*[:：]?[ ]*[가-힣](?:[ ]?[가-힣]){1,3}[ ]?[(（]([一-龯]{2,4})[)）]"),
    # KakaoTalk export: "[가온이] [오후 2:03]"
    re.compile(r"(?m)^\[((?!엄마|아빠|나\]|아내|남편|여보|공지|알림|관리자|상담원|챗봇|고객센터|누나|언니|오빠|형\])[^\]\n]{1,24})\](?=[ ]\[(?:오전|오후)[ ]\d{1,2}:\d{2}\])"),
    re.compile(rf"(?m)^(?:\[?\d{{1,2}}[:.]\d{{2}}\]?[ ])?({_GIVEN})(?=[ ]?:[ ])"),
    # "забери Мирона из садика"
    re.compile(rf"(?i:(?<![а-яё])(?:забер(?:и|ите|у|ём)|встрет(?:ь|ьте|ить)|позвон(?:и|ите|ю|ить)|переда(?:й|йте|м|ть)|скаж(?:и|ите|у)|сказать|напиш(?:и|ите|у)|написать|попрос(?:и|ите|ить)|спрос(?:и|ите|ить)|отда(?:й|йте|м|ть)|отвез(?:и|ите|ти|у)|поздрав(?:ь|ьте|ить|ляем)|привез(?:и|ите|ти)|жду|ждём|люблю|целую|видел[аи]?))[ ]({_GIVEN})(?![А-Яа-яЁё-])"),
)
_NUMBERS: tuple[tuple[re.Pattern[str], Category], ...] = (
    (re.compile(r"(?i:(?<![a-z])(?:hosp(?:ital)?|chart|patient|pt|unit|chi|clinic|file|case|claim|suit|petition|appeal|action|docket|cause|matter|policy|claimant)[ ](?:no\.?|number|num|id|ref(?:erence)?|#))[ ]?[:.#]?[ ]?((?=[A-Z0-9/ -]*\d{3})[A-Z0-9][A-Z0-9/-]{4,17})(?![A-Za-z0-9])"), Category.ID),
    (re.compile(r"(?i:(?<![а-яё])(?:дел[оауе]|материал[а-я]{0,2}|постановлени[еяю]|определени[еяю]|исполнительн[а-я]+ (?:лист|производств)[а-я]*|полис[а-я]?|заявк[аиу]|заявлени[еяю]))[ ]?(?:№|N)[ ]?((?=[^ ]*\d)[0-9А-ЯA-Zа-я]{1,6}(?:[-/][0-9А-ЯA-Zа-я]{1,8}){1,4})(?![\w])"), Category.ID),
)
# "늘봄고 2학년", "늘봄초 정문"
_SCHOOL_KO = re.compile(r"(?<![가-힣])([가-힣]{2,6}(?:초|중|고|여중|여고|유치원|어린이집))(?=[ ]?(?:[1-6]학년|정문|후문|운동장|급식|담임|재학|입학|졸업|전학|동창|동문|학생|교사))")
_NOT_A_SCHOOL = re.compile(r"(?:.*(?:최고|재고|중고|광고|신고|참고|경고|사고|보고|창고|최초|당초|기초|애초|도중|집중|공중|대중|평균|이중|나중|그중|하고|되고|있고|없고|않고|이고|시고)|(?:일반|특성화|국공립|사립|공립|직장|병설|시립|인근|다른|같은|해당|외국어|과학|예술)(?:초|중|고|유치원|어린이집))")
_ATTENDED = re.compile(r"(?i)(?<![a-z])(?:present|apologies|attendees|in attendance|attending|absent|members|participants|panel|cc)[ ]?:([^\n]{4,400})")
_INITIALLED = re.compile(r"(?<![A-Za-z.])(?:[A-Z]\.[ ]?){1,3}(?:Mc|Mac|O['’])?[A-Z][a-z]+(?:-[A-Z][a-z]+)?(?![a-z])")
_TOLD = re.compile(r"(?<![A-Za-z])(?:[Ee]mail|[Cc]all|[Pp]hone|[Tt]ext|[Rr]ing|[Tt]ell|[Aa]sk|[Rr]emind|[Cc]ontact|[Cc]hase|[Mm]eet|[Cc]opy|[Ii]nvite|[Tt]hank|[Mm]essage|[Vv]isit|[Hh]elp|[Pp]ay|[Ll]et)[ ]([A-Z][a-z]{2,14})"
                   r"(?=[ ](?:about|re|to|for|on|by|before|and|at|know|if|that|back|when|tomorrow|today|tonight|again|in|a|the|his|her|their)\b|[.,!?;\n]|$)")


_SHORT_FORMS = frozenset("Wayne Des Dave Steve Mike Jim Joe Sam Dan Matt Rob Bob Nick Tony Terry Sue Liz Jane Ann Debbie Pam Meg Leo Finn Harry Alfie Theo Kim Jo Max Lee".split())
# Also words; a lone one is a person only behind a verb such as "позвони".
_WORDS_RU = re.compile(r"(?:Вер|Надежд|Любов|Роман|Лев|Льв|Слав|Мир(?!о)|Роз|Лили|Марк|Ангел|Август|Май)[а-яё]{0,3}")


class CasePaperDetector:
    name = "case_papers"

    def detect(self, text: str) -> list[TextSpan]:
        found = {(*m.span(1), Category.PERSON) for rule in _PEOPLE for m in rule.finditer(text) if not _WORDS_RU.fullmatch(m.group(1))}
        found |= {(*m.span(1), category) for rule, category in _NUMBERS for m in rule.finditer(text)}
        found |= {(*m.span(1), Category.ORG) for m in _SCHOOL_KO.finditer(text) if not _NOT_A_SCHOOL.fullmatch(m.group(1))}
        for line in _ATTENDED.finditer(text):
            found |= {(line.start(1) + m.start(), line.start(1) + m.end(), Category.PERSON) for m in _INITIALLED.finditer(line.group(1))}
        found |= {(*m.span(1), Category.PERSON) for m in _TOLD.finditer(text)
                  if (m.group(1).lower() in _known() or m.group(1) in _SHORT_FORMS) and m.group(1).lower() not in _ALSO_SOMETHING_ELSE}
        return [TextSpan(start=a, end=b, text=text[a:b], category=c, confidence=0.84, sources=[Source.STRUCTURE], subtype="name_list" if c is Category.PERSON else None)
                for a, b, c in sorted(found, key=lambda f: f[:2])]
