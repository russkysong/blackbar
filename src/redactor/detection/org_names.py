"""Firms, clinics and schools without a legal form: "늘푸른치과", "桜台小学校", "клиника «Здоровый Мир»", "Tamsin's Bakery"."""

from __future__ import annotations

import re

from redactor.detection.korean_vocab import is_word
from redactor.detection.precision import looks_distinctive
from redactor.models import Category, Source, TextSpan

# --- Korean -------------------------------------------------------------------
# These endings are places; whatever stands before them is the name, unless it says which kind.
_PLACE_KO = (
    r"(?:치과(?:의원|병원)?|한의원|한방병원|의원|병원|안과|내과|피부과|정형외과|성형외과|이비인후과|산부인과|소아과|소아청소년과|비뇨기과|신경외과|정신과|정신건강의학과|약국|동물병원|요양원|산후조리원|"
    r"어린이집|유치원|초등학교|중학교|고등학교|초교|여중|여고|학원|교습소|교회|성당|세무회계사무소|세무회계|세무사무소|회계사무소|법률사무소|노무사무소|법무사사무소|특허사무소|"
    r"공인중개사(?:사무소)?|미용실|헤어샵|정비소|카센터|공업사|베이커리|식당|펜션|철물점|인테리어)")
_KIND_KO = frozenset(
    "종합 대학 대학교 요양 재활 한방 전문 일반 개인 대형 동네 근처 인근 해당 우리 저희 무슨 어느 다른 같은 모든 이런 그런 지역 공립 사립 국립 시립 도립 군립 구립 여자 남자 동물 어린이 아동 노인 정신 산업 군 경찰 암 응급 협력 지정 "
    "류마티스 소화기 호흡기 순환기 심장 심혈관 신장 내분비 혈액종양 종양 감염 알레르기 통증 재활의학 노년 소아 흉부 간담췌 대장항문 유방 갑상선 혈관 두경부 구강 구강악안면 척추 관절 수부 위장관 영어 수학 국어 과학 미술 음악 피아노 태권도 입시 보습 논술 컴퓨터 요리 운전 자동차운전 어학 댄스 무용 예체능 국공립 직장 가정 민간 병설 부설 부속 외국어 외국인 특수 대안 실업 공업 상업 농업 인문계 특성화 과학 예술 체육 "
    "남녀 신축 상가 토지 아파트 주거용 상업용 수익형 국내 해외 고급 구내 학생 직원 교내 사내 한식 중식 일식 양식 유명 단골 주변 가까운 외부 내부 실내 사무실 매장 주택 기독 천주 개신 대한 관할 담당 치과 의과 피부 정형 성형 개별 타 본 각 당 "
    "전국 일부 여러 상급 하급 최고 신규 기존 현재 이전 새 옛 두 세 첫 옆 앞 뒤 부모 학부모 교사 선생님 원장 협동 온라인 원격 야간 주간 방문 이동 임시 신설 폐업 휴업 무허가 불법 상위 중소 유아 영유아 장애인 장애아 통합 전통".split())
# These endings are also trades ("자동차산업"), so the part before them must be no word at all.
_TRADE_KO = r"(?:유통|테크놀로지|테크|소프트|시스템즈|시스템|로지스|물류|물산|상사|산업|건설|전자|제약|화학|푸드|식품|디자인|스튜디오|엔지니어링|미디어|엔터테인먼트|컨설팅|바이오|솔루션|모터스|커머스|네트웍스|무역|상회|부동산|섬유|금속|정밀|중공업|전기|통신|캐피탈|벤처스|파트너스|랩스|코스메틱)"
# Only firms are called this, so an ordinary word may stand before it.
_FIRM_ONLY = re.compile(r"테크놀로지|소프트|시스템즈|로지스|모터스|랩스|벤처스|파트너스|네트웍스")
_NOT_A_FIRM = frozenset("정보 첨단 나노 생명 마이크로 모바일 콘텐츠 디지털 글로벌 신규 국내 해외 핵심 블록체인 인공지능 금융 교육 의료".split())
_AFTER_KO = r"(?=(?:은|는|이|가|을|를|의|에|에서|에게|에는|에서는|으로|로|와|과|도|만|까지|부터|이나|나|이랑|랑|하고|입니다|이다|이에요|예요|라는|이라는|에서의)?(?![가-힣]))"
_KOREAN_PLACE = re.compile(rf"(?<![가-힣A-Za-z0-9])([가-힣]{{2,8}}?)({_PLACE_KO}){_AFTER_KO}")
_KOREAN_TRADE = re.compile(rf"(?<![가-힣A-Za-z0-9])([가-힣]{{2,6}}?)({_TRADE_KO}){_AFTER_KO}")

# --- Japanese -----------------------------------------------------------------
_HAN = "一-龯々"
_PLACE_JA = (
    r"(?:こども園|保育園|幼稚園|小学校|中学校|高等学校|高校|学園|歯科(?:医院|クリニック)?|医院|病院|クリニック|薬局|診療所|整骨院|接骨院|動物病院|法律事務所|会計事務所|税理士事務所|行政書士事務所|司法書士事務所|"
    r"運輸|電機|電気工事|製作所|工務店|商店|商会|商事|製菓|製薬|酒造|印刷|不動産|美容室|旅館|食堂|鉄工所|水産|物産|興業|組)")
_JAPANESE_PLACE = re.compile(rf"(?<![{_HAN}ァ-ヶー])((?:[{_HAN}]{{1,6}}?|[ァ-ヶー]{{2,8}}|[ぁ-ん]{{3,6}}(?<![はがをにのでともへ])))({_PLACE_JA})(?![{_HAN}ァ-ヶー])")
_KIND_JA = frozenset(
    "総合 大学 市立 県立 国立 公立 私立 都立 府立 区立 町立 村立 専門 近所 当 本 同 各 他 救急 動物 精神科 地域 中央 付属 附属 大 小 中 母 女子 男子 市内 県内 都内 近隣 近く 有名 個人 一般 民間 認可 無認可 認定 指定 調剤 処方 "
    "全国 海外 国内 地方 大手 中小 番 二人 三人 仕 取 乗 枠 骨 縁 改 番組 地元 外部 顧問 担当 共同 合同 特別 特定 某 老舗 伝統 高級 格安 転院先 紹介先 入院先 かかりつけ 近くの この その どの".split())
_FORM_JA = re.compile(rf"(?:\((?:株|有|同)\)|（(?:株|有|同)）|㈱|㈲)[ 　]?[{_HAN}ァ-ヶーぁ-ん]{{1,10}}?{_PLACE_JA}(?![{_HAN}ァ-ヶー])|(?:\((?:株|有|同)\)|（(?:株|有|同)）|㈱|㈲)[ 　]?[{_HAN}ァ-ヶーA-Za-z0-9ぁ-ん・&]{{2,16}}?(?=(?:は|が|を|に|の|と|で|へ|から|より|様|御中|宛|です|まで)|[^{_HAN}ァ-ヶーA-Za-z0-9ぁ-ん・&]|$)"
                      rf"|(?<![{_HAN}ァ-ヶーA-Za-z])[{_HAN}ァ-ヶーA-Za-z・&]{{2,16}}[ 　]?(?:\((?:株|有)\)|（(?:株|有)）|㈱|㈲)")

# --- Russian ------------------------------------------------------------------
_RUSSIAN = re.compile(
    r"(?<![А-Яа-яЁё])(?i:клиник|агентств|автосервис|автосалон|магазин|салон|кафе|ресторан|фирм|компани|школ|центр|гостиниц|отел|завод|фабрик|банк|фонд|аптек|студи|типографи|издательств|холдинг|груп|сад|санатори|пансионат|поликлиник|"
    r"предприяти|организаци|кооператив|товариществ|мастерск|пекарн|клуб|лагер|театр|ателье|парикмахерск)[а-яё]*(?:[ ][а-яё]+(?:ий|ый|ая|ое|ой|ого|их|ых|ов|а|ы|и|ей))?[ ](«(?!(?:Заказчик|Исполнитель|Подрядчик|Покупатель|Продавец|Арендатор|Арендодатель|Клиент|Общество|Компания|Банк|Агент|Принципал|Лицензиар|Лицензиат|Работодатель|Поставщик|Далее)»)[А-ЯЁA-Z][^»\n]{1,60}»)")
_NUMBERED_RU = re.compile(r"(?<![А-Яа-яЁё])((?i:школ|гимнази|лице|интернат|больниц|поликлиник|роддом|детск[а-яё]+[ ]сад|садик)[а-яё]*[ ]?(?:№|N|номер)[ ]?\d{1,4})(?!\d)")
_FORM_RU = re.compile(r"(?<![А-Яа-яЁё])(?:ООО|ЗАО|ОАО|ПАО|АО|НПО|ТОО|ЧОП|МУП|ГУП)[ ](?:[А-ЯЁ][А-Яа-яЁё-]{2,}(?:[ ][А-ЯЁ][А-Яа-яЁё-]{2,}){0,2})(?![а-яё«])")

# --- English ------------------------------------------------------------------
_KIND_EN = (
    r"(?:(?:(?:General|Community|Memorial|Private|Children's|Veterinary|Animal)[ ])?Hospital|(?:(?:Primary|Junior|Infant|High|Middle|Elementary|Secondary|Grammar|Prep|Nursery|Preparatory)[ ])School|School|Academy|College|Nursery|Kindergarten|"
    r"Bakery|Pharmacy|Plumbing|Motors|Garage|Dental(?:[ ](?:Practice|Care|Clinic|Surgery))?|Clinic|Surgery|Medical[ ](?:Centre|Center|Practice|Group)|Health[ ]Centre|Solicitors|Law[ ](?:Firm|Office|Group)|Accountants|Accounting|"
    r"Roofing|Electrical|Landscaping|Construction|Builders|Interiors|Salon|Barbers|Bistro|Cafe|Café|Restaurant|Grill|Pizzeria|Brewery|Veterinary(?:[ ](?:Clinic|Surgery|Centre))?|Vets|Lettings|Realty|Estate[ ]Agents|Care[ ]Home|"
    r"Nursing[ ]Home|Hotel|Guest[ ]House|Church|Parish|Studios|Logistics|Couriers|Catering|Florists?|Opticians|Physiotherapy)")
_ENGLISH = re.compile(rf"(?<![\w&'’-])((?:St\.?[ ])?[A-Z][a-z]+(?:['’]s)?(?:[ ](?:&[ ]|and[ ])?[A-Z][a-z]+(?:['’]s)?){{0,2}}?)[ ]({_KIND_EN})(?![\w-]|[ ][A-Z][a-z])")
_OPENER_EN = re.compile(r"(?:The|A|An|This|That|Our|Your|My|His|Her|Their|In|At|On|For|From|Each|Every|Any|No|All|Some|Which|What|If|When|Where|Local|Public|Private|New|Old|Any|Other)[ ]")


def _only_a_kind(name: str) -> bool:
    return name in _KIND_KO or any(name.endswith(kind) and is_word(name[:-len(kind)]) for kind in _KIND_KO if len(kind) > 1 and len(name) > len(kind))


class OrgNameDetector:
    name = "org_names"

    def detect(self, text: str) -> list[TextSpan]:
        spans: list[tuple[int, int]] = []
        for m in _KOREAN_PLACE.finditer(text):
            if not _only_a_kind(m.group(1)) and not is_word(m.group(1) + m.group(2)):
                spans.append((m.start(), m.end(2)))
        for m in _KOREAN_TRADE.finditer(text):
            if _FIRM_ONLY.fullmatch(m.group(2)) and len(m.group(1)) <= 4 and m.group(1) not in _NOT_A_FIRM | _KIND_KO:
                spans.append((m.start(), m.end(2)))
            elif not is_word(m.group(1)) and not is_word(m.group(1) + m.group(2)) and not any(is_word(m.group(1)[i:]) and is_word(m.group(1)[:i]) for i in range(2, len(m.group(1)) - 1)):
                spans.append((m.start(), m.end(2)))
        spans += [(m.start(), m.end()) for m in _JAPANESE_PLACE.finditer(text)
                  if m.group(1) not in _KIND_JA and not (m.group(2) == "組" and (len(m.group(1)) != 2 or m.group(1)[0] in "一二三四五六七八九十年"))]
        spans += [m.span() for m in _FORM_JA.finditer(text)]
        spans += [m.span(1) for m in _RUSSIAN.finditer(text)]
        spans += [m.span(1) for m in _NUMBERED_RU.finditer(text)]
        spans += [m.span() for m in _FORM_RU.finditer(text)]
        for m in _ENGLISH.finditer(text):
            opener = _OPENER_EN.match(m.group(1) + " ")
            start = m.start() + (opener.end() if opener else 0)
            name = text[start:m.end(1)]
            if start < m.end(1) and ("St" == name[:2] and name[2:3] in " ." or re.search(r"['’]s$", name) or looks_distinctive(name)):
                spans.append((start, m.end()))
        return [TextSpan(start=a, end=b, text=text[a:b], category=Category.ORG, confidence=0.85, sources=[Source.STRUCTURE], subtype="org_name")
                for a, b in sorted(set(spans))]
