"""Relatives and households: "부 편도식 1955년", "父 蛭子井 剛", "小鳥遊 健・美和子・陽菜", "（夫・剛）", "жена Журба Лада"."""

from __future__ import annotations

import re

from redactor.detection.japanese_names import _FAMILY, _STARTS
from redactor.models import Category, Source, TextSpan

_KO = r"(?:부친|모친|배우자|남편|아내|아들|딸|장남|차남|삼남|장녀|차녀|삼녀|조부|조모|외조부|외조모|시부|시모|장인|장모|형|누나|언니|오빠|남동생|여동생|자녀|며느리|사위|손자|손녀|상주|맏상제|고인|망인|미망인|신랑|신부|혼주)"
_SURNAME_KO = "김이박최정강조윤장임한오서신권황안송류전홍고문양손배백허유남심노하곽성차주우구민나진지엄채원천방공현함변염여추소석선설마길연위표명기반라왕금옥육인맹제모탁국어은편용도산국복봉빙사삼상섭승시아야음이인자저점종좌증지창초춘탄태판팽평포피필호화환후흥황남궁황보제갈선우독고사공"
_NAME_KO = rf"[{_SURNAME_KO}][가-힣]{{1,3}}"
# One letter, "부" or "모", means a parent only on a form line with a birthday, a number or nothing after the name.
_PARENT_KO = re.compile(rf"(?:^|(?<=\n))[ \t]*(?:부|모|처|자|녀|본인)[ \t:：]+({_NAME_KO})(?=[ \t]*(?:\(|\d{{2,4}}[년.-]|\d{{6}}-|\r?\n|$))")
_RELATIVE_KO = re.compile(rf"(?<![가-힣]){_KO}[ \t]*[:：][ \t]*({_NAME_KO}(?:[ ]?[,·/][ ]?{_NAME_KO}){{0,6}})(?=[ \t]*(?:\(|\r?\n|$|[.;]))")
_NOT_KO = re.compile(r"(?:없음|미상|사망|해당|무직|성명|이름|관계|동의|서명|연락|전화|주소|생략|미정|확인|별도|상동|동일|기타|학생|학년|대학|회사|직장|주부|유치원|어린이|취업|군인|안녕|동거|별거|이하|아래|위와)")

_JA = r"(?:父|母|夫|妻|長男|長女|次男|次女|二男|二女|三男|三女|兄|弟|姉|妹|祖父|祖母|義父|義母|養父|養母|孫|子|続柄|喪主|故|新郎|新婦|世帯主|保護者|緊急連絡先)"
_CHAR_JA = "一-龯々ぁ-んァ-ヶー"
_RELATIVE_JA = re.compile(rf"(?<![{_CHAR_JA}]){_JA}[ 　]*[:：]?[ 　]+((?!側|家|方|体|会|会社|団体|性|音|語|校|国|港|胎|乳|供|機|兄|弟|姉|妹|父|母|夫|妻|子)[一-龯々]{{1,6}}[ 　](?![のはがをにとでもへや](?:[ 　]|$))[{_CHAR_JA}]{{1,5}})(?=[ 　]*(?:[ 　\n(（、。/]|$))")
_IN_BRACKETS_JA = re.compile(rf"[（(](?:夫|妻|父|母|長男|長女|次男|次女|兄|弟|姉|妹|祖父|祖母|息子|娘)[・:：、 　]([{_CHAR_JA}]{{1,8}}?)(?:さん|様)?[）)]")
_NOT_JA = re.compile(r"(?:昨日|本日|今日|明日|先日|今朝|昨夜|欠席|出席|遅刻|早退|不在|退社|出社|出張|休暇|有給|会議|在宅|外出|直行|直帰|了解|連絡|確認|至急|以上|他|ほか|各位|御中).*")
_HOUSEHOLD_JA = re.compile(rf"(?<![{_CHAR_JA}]){_STARTS}(?:{_FAMILY})[ 　]?[{_CHAR_JA}]{{1,4}}((?:[ 　]?[・、][ 　]?[{_CHAR_JA}]{{1,5}}){{1,6}})(?=[ 　]*(?:[(（\n]|$))")
_LABEL_JA = re.compile(r"(?:お?名前|氏名|フリガナ|ふりがな|患者名?|ご芳名|ご氏名|受診者|予約者|宿泊者)[ 　]*[:：][ 　]*((?!カタカナ|フリガナ|ヒラガナ|ローマ)[ァ-ヶー]{2,8}[ 　](?!フリガナ)[ァ-ヶー]{2,8}|[ぁ-ん]{2,8}[ 　][ぁ-ん]{2,8})(?=[ 　]*(?:様|さん|[(（\n、]|$))")

_RELATIVE_RU = re.compile(
    r"(?<![А-Яа-яЁё])(?i:отец|мать|муж|жена|супруга?|сын|дочь|брат|сестра|бабушка|дедушка|опекун|наследник|наследница|завещатель|доверенное лицо)[ ]*[:—–-]?[ ]+"
    r"((?!Российск|Москв|Федерац|Республик)[А-ЯЁ][а-яё]+(?:-[А-ЯЁ][а-яё]+)?(?:[ ][А-ЯЁ][а-яё]+){1,2}|[А-ЯЁ][а-яё]+[ ][А-ЯЁ]\.[ ]?[А-ЯЁ]\.)")
_RELATIVE_EN = re.compile(
    r"(?<![A-Za-z])(?:mother|father|husband|wife|son|daughter|brother|sister|niece|nephew|aunt|uncle|cousin|grandmother|grandfather|grandson|granddaughter|stepmother|stepfather|partner|fianc[ée]e?|widow|widower|executor|executrix|godmother|godfather)"
    r"(?:[ ]?[:,–-])?[ ]((?!The|And|But|Who|Is|Was|Has|Will|At|In|On|Of|To|Church|Day|School|January|February|March|April|May|June|July|August|September|October|November|December|Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)"
    r"[A-ZÀ-Þ](?:[a-zß-ÿ]+|[A-ZÀ-Þ]+)(?:-[A-ZÀ-Þ][a-zß-ÿ]+)?[ ][A-ZÀ-Þ](?:[a-zß-ÿ]+|[A-ZÀ-Þ]+)(?:-[A-ZÀ-Þ][a-zß-ÿ]+)?)(?![\w])")


class RelativeDetector:
    name = "relatives"

    def detect(self, text: str) -> list[TextSpan]:
        found = [m.span(1) for m in _PARENT_KO.finditer(text) if not _NOT_KO.search(m.group(1))]
        for m in _RELATIVE_KO.finditer(text):
            found += [(m.start(1) + n.start(), m.start(1) + n.end()) for n in re.finditer(r"[가-힣]{2,4}", m.group(1)) if not _NOT_KO.search(n.group())]
        found += [m.span(1) for rule in (_RELATIVE_JA, _IN_BRACKETS_JA, _LABEL_JA, _RELATIVE_RU, _RELATIVE_EN) for m in rule.finditer(text)]
        for m in _HOUSEHOLD_JA.finditer(text):
            found += [(m.start(1) + n.start(), m.start(1) + n.end()) for n in re.finditer(rf"[{_CHAR_JA}]+", m.group(1)) if not _NOT_JA.fullmatch(n.group())]
        return [TextSpan(start=a, end=b, text=text[a:b], category=Category.PERSON, confidence=0.86, sources=[Source.STRUCTURE], subtype="name_list") for a, b in sorted(set(found))]
