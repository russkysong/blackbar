"""Names written in the script or word order of another language.

"응우옌 반 남 씨", "Ms. 田中", "왕샤오밍(王小明)", "Клиент: Танака Хироси", "マリア・サントスは", "Michael 최".
"""

from __future__ import annotations

import re

from redactor.models import Category, Source, TextSpan

_HAN = "一-鿿々"
_LATIN = r"[A-ZÀ-ÞĀ-Ž][a-zà-ÿā-ž]+(?:[-'’][A-ZÀ-ÞĀ-Ža-zà-ÿā-ž]+){0,2}"

# Family names as Korean spells them, then Western given names.
_FOREIGN_IN_KOREAN = (
    r"(?:응우옌|응웬|쩐|팜|호앙|부이|도안|즈엉|딘|스즈키|다나카|와타나베|이토|야마모토|나카무라|고바야시|가토|요시다|야마다|사사키|야마구치|마쓰모토|이노우에|기무라|하야시|시미즈|"
    r"야마자키|이케다|하시모토|아베|이시카와|오가와|후지타|오카다|하세가와|무라카미|곤도|사이토|엔도|아오키|사카모토|후쿠다|니시무라|"
    r"알렉산드르|알렉세이|드미트리|세르게이|블라디미르|이반|니콜라이|미하일|안드레이|올가|나탈리아|나탈리야|엘레나|타티아나|이리나|스베틀라나|예카테리나|안나|마리아|마리야|"
    r"마이클|제임스|데이비드|로버트|윌리엄|리처드|토머스|토마스|찰스|크리스토퍼|대니얼|다니엘|매튜|앤서니|마크|스티븐|앤드루|조슈아|케빈|브라이언|조지|에드워드|제이슨|라이언|에밀리|"
    r"메리|퍼트리샤|제니퍼|린다|엘리자베스|바버라|수전|제시카|세라|사라|캐런|리사|낸시|샌드라|애슐리|킴벌리|도나|미셸|캐럴|어맨다|멜리사|데버라|스테퍼니|리베카|로라|헬렌|샤론|소피아|"
    r"무함마드|모하메드|아흐메드|압둘|하산|파티마|아이샤|호세|후안|카를로스|루이스|페드로|바트|체렝|산체스|가르시아)")
_CHINESE_IN_KOREAN = r"(?:왕|장|리|류|천|황|저우|우|쉬|쑨|마|주|후|궈|허|린|양|자오)"
_FOREIGN_NAME = rf"{_FOREIGN_IN_KOREAN}(?:[ ][가-힣]{{1,6}}){{1,3}}?"
_IN_KOREAN = [
    re.compile(rf"(?<![가-힣])({_FOREIGN_NAME})(?=[ ](?:씨|님|군|양)(?![가-힣]*[가-힣]{{3}})|[ ](?:부장|과장|대리|차장|사원|대표|이사|팀장|주임|실장|교수|박사|선생|선수|감독|기자|변호사)(?![가-힣]{{3}}))"),
    re.compile(rf"(?:수신|발신|참조|성명|이름|담당자?|계약자|신청인|근로자|피해자|피의자|보호자|환자|고객|임차인|임대인|대표자?|사단장|대통령|장관|총리|대사|감독|작가|교수|국적의|출신의|출신|동료|남편|아내|배우자)[ ]?[:：]?[ ]?"
               rf"({_FOREIGN_IN_KOREAN}(?:[ ][가-힣]{{1,3}}(?=[ ])){{0,2}}[ ][가-힣]{{1,6}}?)(?=(?:은|는|이|가|을|를|의|에게|와|과|께서)?(?:[^가-힣 ]|[ ]|$))"),
]

_LATIN_TITLE_THEN_HAN = re.compile(rf"\b(?:Mr|Mrs|Ms|Miss|Dr|Prof)\b\.?[ ]([{_HAN}]{{2,4}}(?:[ ][{_HAN}]{{1,3}})?)(?![{_HAN}ァ-ヶー])")
_HAN_THEN_KOREAN_TITLE = re.compile(rf"(?<![{_HAN}])([{_HAN}]{{2,4}})(?=[ ]?(?:님|씨)(?![가-힣]*[가-힣]{{3}}))")
_LATIN_AND_KOREAN_SURNAME = re.compile(
    rf"(?<![A-Za-z가-힣'’-])({_LATIN}[ ][김이박최정강조윤장임한오서신권황안송홍유고문양손배백허남심노곽성차주우구민])(?=[ ]?(?:님|씨|대표|이사(?!회)|부장|과장|교수|변호사|박사))"
    rf"|(?:대표이사|대표|이사|사장|회장|부장|과장|차장|팀장|교수|변호사|박사|담당자?|강사|작가)[ ]({_LATIN}[ ][김박최정강조윤임한오서신권황안송홍유고문양손배백허남심노곽성차구민])(?=(?:은|는|이|가|을|를|의|와|과|에게)?(?:[^가-힣]|$))")
_NOT_A_GIVEN_LATIN = re.compile(r"(?i)(?:page|table|figure|section|chapter|part|item|type|model|version|level|step|class|grade|phase|unit|room|floor|line|team|case|option|note|vol|plan|zone|area|box|key|day|week|gate|google|apple|samsung|naver|kakao|microsoft|amazon|windows)\b")

_KATAKANA_GIVEN = (
    r"(?:マリア|ジョン|マイケル|ジェームズ|デイビッド|デビッド|ロバート|ウィリアム|リチャード|トーマス|トマス|チャールズ|クリストファー|クリス|ダニエル|マシュー|アンソニー|マーク|スティーブン|スティーブ|ポール|アンドリュー|"
    r"ジョシュア|ケビン|ブライアン|ジョージ|エドワード|ジェイソン|ライアン|メアリー|パトリシア|ジェニファー|リンダ|エリザベス|バーバラ|スーザン|ジェシカ|サラ|カレン|リサ|ナンシー|サンドラ|アシュリー|エミリー|ミシェル|"
    r"キャロル|アマンダ|メリッサ|デボラ|ステファニー|レベッカ|ローラ|ヘレン|ソフィア|アンナ|アレクサンドル|アレクセイ|ドミトリー|セルゲイ|ウラジーミル|イワン|ニコライ|オルガ|ナタリア|エレナ|タチアナ|イリーナ|"
    r"ホセ|フアン|カルロス|ルイス|ペドロ|ムハンマド|モハメド|アフメド|ハッサン|ファティマ|グエン|チャン|ファム|キム|パク|チェ|チョン|ユン|リー)")
_KATAKANA = re.compile(rf"(?<![ァ-ヶー・])({_KATAKANA_GIVEN}(?:[・＝][ァ-ヶー]{{2,10}}){{1,3}})(?![ァ-ヶー・])")
_NOT_A_KATAKANA_NAME = re.compile(r".*・(?:ホテル|ストリート|アベニュー|カンパニー|ジャパン|インク|グループ|テクノロジー|エレクトロニクス|サービス|センター|シティ|ビル|ホール|スクール|ストア|バンク|タイムズ|ポスト)$")

# Russian spells Korean, Chinese and Vietnamese names in short capitalised syllables.
_SHORT_RU = re.compile(r"(?<![А-Яа-яЁё-])((?:(?:Ким|Пак|Цой|Чой|Чон|Чжон|Чжан|Лю|Чэнь|Нгуен|Фам)(?:[ ][А-ЯЁ][а-яё]{1,6}(?:-[А-ЯЁа-яё][а-яё]{1,5})?){1,2}|(?:Тен|Ли|Лим|Юн|Чан|Хан|Кан|Нам|Хон|Сон|Шин|Ван)(?:[ ](?!Он\b|Вы\b|Мы\b)[А-ЯЁ][а-яё]{1,4}){2}))(?![а-яё-])")

# "Park, Min-jun <minjun.park@example.com>"
_BEFORE_MAIL = re.compile(rf"(?<![A-Za-z,'’-])({_LATIN},[ ]{_LATIN}(?:[ ](?:{_LATIN}|[A-Z]\.))?)(?=[ ]?[<(\[][ ]?[\w.+-]+@)")
_INITIALS_AFTER = r"[A-Z][a-z]{1,14}[ ][A-Z]\.[ ]?[A-Z]\."
_COPIED = re.compile(rf"(?i:\b(?:cc|bcc|to|from|by|author|authors|attn)\b)[ ]?[:：][ ]?({_INITIALS_AFTER}(?:[ ]?[;,][ ]?{_INITIALS_AFTER})*)")

_IN_LATIN_LETTERS = re.compile(
    r"(?:성명|이름|영문명|氏名|名前|ローマ字|英文名|(?i:имя|фио|фамилия)|(?i:name))[ ]?(?:[(（][^()（）\n]{1,12}[)）])[ ]?[:：][ ]?(?!First|Last|Please|Full|Enter|Print|Block|N/A)([A-Z][A-Za-z'’-]+(?:[ ,/]{1,2}[A-Z][A-Za-z'’-]*\.?){1,3})(?=[ \t]*(?:$|[\n,;/|(（]))", re.M)
_LABELLED_RU = re.compile(
    r"(?i:клиент(?:ка)?|заказчик|покупатель|получатель|отправитель|пациент(?:ка)?|арендатор|контактное лицо|фио|имя|сотрудник|гость|пассажир)[ ]?[:：][ ]?([А-ЯЁ][а-яё]+(?:-[А-ЯЁ][а-яё]+)?(?:[ ][А-ЯЁ][а-яё]+){1,2})(?=[ \t]*(?:$|[\n,;/|(]))", re.M)
_NOT_A_NAME_RU = re.compile(r"(?i).*(?:банк|общество|компания|фирма|завод|центр|магазин|служба|отдел|управление|министерство|университет|больница|школа|институт|фонд|союз|группа|офис|склад|область|район|город|(?:ск|н)(?:ий|ая|ое|ый))(?![а-яё])")

_PLACES = frozenset("東京 大阪 京都 名古屋 横浜 神戸 福岡 札幌 日本 韓国 中国 台湾 香港 北京 上海 米国 英国 会社 弁護士 先生 社長 部長 担当 担当者 顧客 韓國 中國 美國 大韓民國 社長 會長 代表".split())

_HAN_BESIDE = re.compile(rf"(?<=[가-힣A-Za-z])[ ]?[(（]([{_HAN}]{{2,4}})[)）]")


class MixedNameDetector:
    name = "mixed_names"

    def detect(self, text: str) -> list[TextSpan]:
        spans: list[tuple[int, int]] = []
        for pattern in (_LATIN_TITLE_THEN_HAN, _HAN_THEN_KOREAN_TITLE):
            spans += [m.span(1) for m in pattern.finditer(text) if m.group(1) not in _PLACES]
        for pattern in (*_IN_KOREAN, _SHORT_RU, _BEFORE_MAIL, _IN_LATIN_LETTERS):
            spans += [m.span(1) for m in pattern.finditer(text)]
        spans += [m.span(m.lastindex) for m in _LATIN_AND_KOREAN_SURNAME.finditer(text) if not _NOT_A_GIVEN_LATIN.match(m.group(m.lastindex))]
        spans += [m.span(1) for m in _KATAKANA.finditer(text) if not _NOT_A_KATAKANA_NAME.match(m.group(1))]
        spans += [m.span(1) for m in _LABELLED_RU.finditer(text) if not _NOT_A_NAME_RU.match(m.group(1))]
        for m in _COPIED.finditer(text):
            spans += [(m.start(1) + n.start(), m.start(1) + n.end()) for n in re.finditer(_INITIALS_AFTER, m.group(1))]
        # "왕샤오밍(王小明)": the characters repeat the name before them, one for each syllable.
        for m in _HAN_BESIDE.finditer(text):
            before = re.search(r"[가-힣]{2,8}$", text[max(0, m.start() - 8):m.start()])
            if before and re.match(rf"{_FOREIGN_IN_KOREAN}|{_CHINESE_IN_KOREAN}", before.group()) and before.group() not in ("주소", "장소", "주주", "주의") and m.group(1)[0] in "王张張李刘劉陈陳黄黃周吴吳徐孙孫马馬朱胡郭何林铃鈴田渡伊山中小加吉佐松井木":
                spans.append(m.span(1))
        return [TextSpan(start=a, end=b, text=text[a:b], category=Category.PERSON, confidence=0.88, sources=[Source.STRUCTURE], subtype="name_list")
                for a, b in sorted(set(spans))]
