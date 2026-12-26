"""Values that only their label makes private: handles, plates, VINs, policies, birthdays.

"tmarchetti88", "LK19 XDP" and "87.03.14" look like ordinary codes, so nothing here
fires without the label in front of the value.
"""

from __future__ import annotations

import re

from redactor.detection.checksums import luhn_ok
from redactor.models import Category, Source, TextSpan

_SEP = r"[ \t]*(?:[:：#=]|은|는|は|is|—|-)?[ \t]*"
_SERVICE = (r"(?:instagram|insta|telegram|twitter|tiktok|snapchat|facebook|discord|skype|wechat|whatsapp|github|line|kakao(?:talk)?|"
            r"인스타(?:그램)?|텔레그램|트위터|카카오톡|카톡|라인|インスタ(?:グラム)?|ツイッター|ライン|телеграмм?|тг|инстаграм|скайп|ватсап)")
_HANDLE = r"@[A-Za-z0-9](?:[A-Za-z0-9_.]{1,28}[A-Za-z0-9_])"
_USER = r"(?=[A-Za-z_.-]*(?:[0-9_]|\.[A-Za-z0-9]))[A-Za-z][A-Za-z0-9_.-]{2,28}[A-Za-z0-9_]"

_USER_WITH_NUMBER = r"(?=[A-Za-z_.-]*[0-9])[A-Za-z][A-Za-z0-9_.-]{2,28}[A-Za-z0-9_]"

_OTHER_SCRIPT = "가-힣ぁ-んァ-ヶ一-龯А-Яа-яё"
_CODE_WORD = r"[ ]?(?:파일|함수|변수|테이블|컬럼|모델|버전|필드|이미지|서버|오류|에러|테스트|ファイル|関数|変数|テーブル|エラー|файл|функци|ошибк|таблиц|переменн)"

_RULES: tuple[tuple[re.Pattern[str], Category], ...] = (
    (re.compile(rf"(?i:(?<![A-Za-z가-힣]){_SERVICE})(?:[ \t]*(?i:id|handle|account|아이디|계정))?{_SEP}({_HANDLE})(?![\w@])"), Category.ID),
    (re.compile(rf"(?i:(?<![A-Za-z가-힣]){_SERVICE})[ \t]*(?i:id|handle|account|username|아이디|계정)?[ \t]*[:：][ \t]*({_USER})(?![\w@])"), Category.ID),
    (re.compile(rf"(?i:(?<![A-Za-z])(?:login|log-in|username|user[ \t]name|user[ \t]?id|screen[ \t]name))[ \t]*(?:[:：=]|is)[ \t]*({_USER})(?![\w@])"), Category.ID),
    (re.compile(rf"(?:логин|ник)[ \t]*[:：—-][ \t]*({_USER})(?![\w@])", re.I), Category.ID),
    # Korean and Japanese mobiles typed in one go, and numbers spread out or half bracketed
    (re.compile(r"(?<![\d.,-])(01[016789]\d{7,8}|0[789]0\d{8})(?![\d-])"), Category.PHONE),
    (re.compile(r"(?<![\d.,-])(0\d{1,2}[ ]?\)[ ]?\d{3,4}[ ]?-[ ]?\d{4}|01[016789][ ]?\.[ ]?\d{3,4}[ ]?\.[ ]?\d{4})(?![\d-])"), Category.PHONE),
    # A masked resident number still shows the birthday and the sex
    (re.compile(r"(?<![\d-])(\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])[ ]?-[ ]?[1-8][*●•xX○×]{4,6})(?![\w*●•○×])"), Category.GOV_ID),
    (re.compile(r"(?:공동현관|현관(?:문)?|도어락|대문)[ ]?(?:비번|비밀번호|출입번호|번호)?[ ]?[:：]?[ ]?([#*]?[ ]?\d{4,8}[ ]?[#*]{0,2})(?![\d가-힣-])"), Category.ID),
    (re.compile(r"(?i:(?<![A-Za-z가-힣._-])(?:id|handle|nick(?:name)?|아이디|닉네임|닉|ユーザー名|アカウント))[ \t]*(?:[(（][A-Za-z가-힣 ]{2,12}[)）])?[ \t]*[:：][ \t]*((?=[A-Za-z_.-]*[0-9])[A-Za-z][A-Za-z0-9_.-]{2,28}[A-Za-z0-9])(?![\w@])"), Category.ID),
    # An account name alone on its line, as in a signature: "dal_5945".
    (re.compile(r"(?m)^[ \t]*((?=.{6,24}$)[a-z]{2,12}[._][a-z]{0,8}\d{2,6})[ \t]*$"), Category.ID),
    (re.compile(r"(?<![\w가-힣])([가-힣]{1,6}_\d{2,6})(?=[ \t]?(?:아이디|계정|님))"), Category.ID),
    # "reach me on the handle oak.jay50", "인스타 아이디 좀 알려줘 river_0560"
    (re.compile(rf"(?i:(?<![A-Za-z])(?:handle|username|user[ \t]name|screen[ \t]name|login))[ \t]+({_USER_WITH_NUMBER})(?![\w@])"), Category.ID),
    (re.compile(r"(?:契約者|契約|会員|顧客|お客様|証券|保険証券|被保険者|加入者|利用者|社員|従業員|学籍|診察券|受付|整理|伝票|予約|注文|お問い合わせ|追跡)(?:番号|No\.?|ID)[ 　:：#は]*([A-Z]{0,3}-?\d{5,14}(?:-\d{1,6}){0,2})(?![\d-])"), Category.ID),
    # The Russian health policy has sixteen digits; people quote it without a word.
    (re.compile(r"(?<=[А-Яа-яЁё][ \n])(\d{4} \d{4} \d{4} \d{4})(?![ ]?\d)"), Category.GOV_ID),
    (re.compile(r"(?<![\d ])(\d{4} \d{4} \d{4} \d{4})(?=[ ]?[—–-]?[ ][А-Яа-яЁё])"), Category.GOV_ID),
    (re.compile(r"(?:普通|当座|貯蓄)(?:預金|口座)?[ 　:：]*(?:(?i:no)\.?|番号)?[ 　:：]*(\d{7})(?!\d)"), Category.BANK),
    # Russian accounts have twenty digits and open with their kind.
    (re.compile(r"(?<![\d.])(4(?:0[1-8]|2[0-6]|5\d)(?:[ .-]?\d){17})(?!\d)"), Category.BANK),
    (re.compile(r"(?<![가-힣])(?:신한|국민|우리|하나|농협|기업|수협|신협|새마을(?:금고)?|우체국|카카오(?:뱅크)?|토스(?:뱅크)?|케이뱅크|제일|씨티|부산|대구|광주|전북|경남|제주|산업)(?:은행)?[ \t:：]*(\d{2,6}-\d{2,6}-\d{2,8}(?:-\d{1,3})?)(?![\d-])"), Category.BANK),
    (re.compile(r"(?:면허|자격증?)[ ]?(?:번호)?[ \t:：]*제?[ ]?(\d{4,8})[ ]?호(?![가-힣]*[ ]?특허)"), Category.GOV_ID),
    (re.compile(r"(?:(?<![A-Za-z])(?:PNR|(?i:booking|reservation|confirmation|record locator)(?i:[ ](?:ref(?:erence)?|code|no\.?|number|id))?)|예약[ ]?(?:번호|코드)|номер брони|бронь|код бронирования)[ \t]*[:：#]?[ \t]*((?=[A-Z0-9]*[A-Z])(?=[A-Z0-9]*\d)[A-Z0-9]{5,10})(?![A-Za-z0-9])"), Category.ID),
    (re.compile(r"(?<![A-Za-z])(?:FF|FFP|FQTV|(?i:frequent flyer|mileage|loyalty)(?i:[ ](?:no\.?|number|card))?|마일리지|스카이패스|회원)[ \t]*[:：#]?[ \t]*(?:[A-Z]{2,5}[ ]?)?(\d{7,12})(?!\d)"), Category.ID),
    (re.compile(r"(?i:истори[ияей]+ болезни|медкарт[аы]|медицинск[а-я]+ карт[аы]|амбулаторн[а-я]+ карт[аы])[ ]*(?:№|N|номер)[ ]?(\d{2,8}(?:[/-]\d{1,4})?)(?!\d)"), Category.ID),
    (re.compile(r"(?i:(?<![a-z])ref(?:erence)?)[ ]?[:.#][ ]?([A-Z]{2,5}[ -]?\d{5,12})(?!\d)"), Category.ID),
    (re.compile(r"(?i:прожива[а-я]+|адрес[а-я]*|прописан[а-я]*|зарегистрирован[а-я]*)(?:[ ]по адресу)?[ ]?:[ ]?([А-ЯЁ][^\n;:]{4,90}?\d+[а-яА-Я]?(?:[-/]\d+)?)(?=[.;\n]|[ ]*$|,[ ](?:тел|паспорт))"), Category.ADDRESS),
    (re.compile(r"(〒[ ]?\d{3}[-‐－ー]?\d{4}(?:[ 　]?[一-龯々][一-龯々ぁ-んァ-ヶー0-9０-９\-－−丁目番地号]{3,40})?)"), Category.ADDRESS),
    # A mistyped IBAN fails its check digits and is still somebody's account.
    (re.compile(r"(?<![A-Za-z0-9])([A-Z]{2}\d{2}(?:[ ][A-Z0-9]{4}){3,7}(?:[ ][A-Z0-9]{1,3})?)(?![A-Za-z0-9])"), Category.BANK),
    (re.compile(r"(?i:iban)[ \t]*(?i:no\.?|number|nr\.?)?[ \t]*[:：#]?[ \t]*([A-Z]{2}\d{2}[A-Z0-9]{11,30})(?![A-Za-z0-9])"), Category.BANK),
    # "left a note for finch.moor05": two words and a number, not a file or a version.
    (re.compile(r"(?<![\w./@#$%{<=\\-])(?!(?:python|node|java|ruby|numpy|test|www|lib|version|release|chapter|section|figure|table|fig|sec|hashlib|crypto)\.)([a-z]{3,14}\.(?!sha|utf|iso|win|linux|x\d|v\d|base|int|float|uint|md\d|mp\d|blake|crc|aes|rsa|step|page|part|line|col|row)[a-z]{3,14}\d{2,4})(?![\w@(\[=/-]|\.[a-z0-9])"), Category.ID),
    # Only beside another script: in English text "http_404" and "python_312" have the same shape.
    (re.compile(rf"(?:(?<=[{_OTHER_SCRIPT}])|(?<=[{_OTHER_SCRIPT}][ :：.,!?\n])|(?<=[{_OTHER_SCRIPT}][:：.,!?][ \n]))([a-z]{{3,14}}_\d{{3,5}})(?![\w(\[=-]|\.[a-z0-9]|[ ]?[=(]|{_CODE_WORD})"), Category.ID),
    (re.compile(rf"(?<![A-Za-z0-9_./@#$%{{<=-])([a-z]{{3,14}}_\d{{3,5}})(?=[ ]?[{_OTHER_SCRIPT}])(?!{_CODE_WORD})"), Category.ID),
    (re.compile(r"(?i:policy(?:[ ]?(?:no|number))?|member(?:ship)?(?:[ ]?(?:no|number|id))?|insurance(?:[ ]?(?:no|number))?|полис[а-я]*|политик[а-я]*|страховк[а-я]*|ОМС)(?:[ ]?/[ ]?(?:номер|no\.?|number|№))?\.?[ ]?[:：#№]?[ ]?(\d{4} \d{4} \d{4} \d{4})(?![ ]?\d)"), Category.ID),
    # "患者：小野 俊一（83836129）", "保険証確認。61748761"
    (re.compile(r"(?:患者|利用者|入院|受診者|被保険者)[ 　]*[:：]?[ 　]*[一-龯々ぁ-んァ-ヶー 　]{2,10}[（(][ ]?(\d{6,10})[ ]?[)）]"), Category.ID),
    (re.compile(r"(?:保険証|資格確認書|診察券)[^\n\d]{0,8}[。:：\n 　]{1,3}(\d{6,10})(?!\d)"), Category.ID),
    # Birthdays without a year, or with a short one
    (re.compile(r"(?<!\d)(\d{2}년[ ]?\d{1,2}월[ ]?\d{1,2}일)[ ]?생(?![산성활명방])"), Category.DATE),
    (re.compile(r"(?<!\d)(\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01]))[ ]?생(?![산성활명방])"), Category.DATE),
    (re.compile(r"생(?:일|신)(?:은|이|는)?[ ]?[:：]?[ ]?((?:음력|양력)?[ ]?\d{1,2}월[ ]?\d{1,2}일)"), Category.DATE),
    (re.compile(r"(?i:день рождения|дня рождения|днём рождения)[ ]?(?:[:：—-]|у \S+)?[ ]?(\d{1,2}[ ](?:января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря))"), Category.DATE),
    # Licences, passports, certificates and parcels
    (re.compile(r"(?i:\b(?:driver'?s?|driving)[ ](?:licen[cs]e|lic\.?)(?:[ ](?:no\.?|number|#))?)[ ]?[:#]?[ ]?((?=[A-Z0-9-]*\d{4})[A-Z0-9][A-Z0-9-]{5,19}[A-Z0-9])(?![A-Za-z0-9])"), Category.GOV_ID),
    (re.compile(r"(?:旅券|パスポート)(?:番号)?[ 　]*[:：は]?[ 　]*([A-Z]{2}[ ]?\d{7})(?!\d)"), Category.GOV_ID),
    (re.compile(r"(?:運転)?免許(?:証)?(?:の)?番号[ 　]*[:：は]?[ 　]*第?[ 　]?(\d{12})(?!\d)"), Category.GOV_ID),
    (re.compile(r"(?i:свидетельств[оауе][ ]о[ ](?:рождении|браке|смерти|регистрации)[а-яё ]{0,20}?)[ ]?[:№]?[ ]?([IVXLC]{1,5}-[А-Я]{2}[ ]?(?:№[ ]?)?\d{6})(?!\d)"), Category.GOV_ID),
    (re.compile(r"(?<![A-Za-z0-9])(1Z[A-Z0-9]{16})(?![A-Za-z0-9])"), Category.ID),
    (re.compile(r"(?i:\b(?:licen[cs]e[ ])?plate(?:[ ](?:no\.?|number))?|\breg(?:istration)?(?:[ ](?:no\.?|number|plate)))[ ]?[:#]?[ ]?((?=[A-Z0-9 -]*\d)(?=[A-Z0-9 -]*[A-Z])[A-Z0-9]{2,4}[ -]?[A-Z0-9]{2,4})(?![A-Za-z0-9])"), Category.ID),
    # A point on the map to about ten metres
    (re.compile(r"(?<![\d.,-])(-?[1-8]\d\.\d{4,8},[ ]?-?1?\d?\d\.\d{4,8})(?![\d.,]\d|\d)"), Category.ADDRESS),
    (re.compile(r"(?:카카오(?:뱅크)?|카뱅|토스(?:뱅크)?|케이뱅크)[ ]?(?:계좌)?[ ]?[:：]?[ ]?(\d{3,4}-\d{2,4}-\d{4,7}(?:-\d{1,3})?)(?!\d)"), Category.BANK),
    # Plates, whose shape alone is enough in Russia and Britain
    (re.compile(r"(?<![А-Яа-яA-Za-z0-9])([АВЕКМНОРСТУХ]\d{3}[АВЕКМНОРСТУХ]{2}[ ]?\d{2,3})(?![А-Яа-яA-Za-z0-9])"), Category.ID),
    (re.compile(r"(?<![A-Za-z0-9])([A-HJ-PR-Y][A-HJ-PR-Z](?:0[1-9]|[1-7]\d)[ ][A-HJ-PR-Z]{3})(?![A-Za-z0-9])"), Category.ID),
    (re.compile(r"(?<![\d-])(\d{3}-\d{3}-\d{3}[ -]\d{2})(?![\d-])"), Category.GOV_ID),
    (re.compile(r"(?i:(?:vehicle|car|van|number)[ \t]+(?:registration|reg|plate)|licen[cs]e[ \t]+plate|registration[ \t]+(?:plate|mark)|\breg\.?)"
                r"(?:[ \t]+(?i:no\.?|number|mark))?" + _SEP +
                r"((?=[A-Z0-9 -]*[0-9])(?=[A-Z0-9 -]*[A-Z])[A-Z0-9]{1,4}[ -]?[A-Z0-9]{2,4}(?:[ -]?[A-Z0-9]{1,3})?)(?![A-Za-z0-9])"), Category.ID),
    (re.compile(r"(?<![一-龥])([一-龥ぁ-ん]{1,4}[ 　]?[0-9]{2,3}[ 　]?[ぁ-ん][ 　]?(?:[0-9]{1,2}-[0-9]{2}|[・･.]{1,3}[0-9]{1,3}))(?![0-9])"), Category.ID),
    (re.compile(r"(?<![一-龥])([一-龥]{1,3}[0-9]{3}[あいうえかきくけこさすせそたちつてなぬねひふほまみむめもやゆよらりるれろわ][0-9]{4})(?![0-9])"), Category.ID),
    (re.compile(r"(?i:гос\.?[ \t]?номер|номер[ \t]+(?:автомобиля|машины)|регистрационный[ \t]+знак)" + _SEP +
                r"([АВЕКМНОРСТУХABEKMHOPCTYX][ \t]?\d{3}[ \t]?[АВЕКМНОРСТУХABEKMHOPCTYX]{2}[ \t]?\d{2,3}(?:[ \t]?RUS)?)(?!\d)"), Category.ID),
    (re.compile(r"(?i:\bVIN\b|vehicle[ \t]+identification[ \t]+number|차대번호|車台番号|вин)(?:[ \t]*(?i:no\.?|number|code))?" + _SEP +
                r"([A-HJ-NPR-Z0-9]{17})(?![A-Za-z0-9])"), Category.ID),
    # Secrets: a password needs a digit or a sign in it, so "Password: required" stays
    (re.compile(r"(?:(?i:\bpass(?:word|code|phrase)|\bpasswd|\bpwd|\bparol|пароль)|비밀[ ]?번호|비번|패스워드|암호|パスワード|暗証番号)[ \t]*(?:[:：=]|\bis\b|は|은|는)[ \t]*[\"'“「]?"
                r"((?=[!-~]*[0-9!@#$%^&*?~+=_])(?=[!-~]*[A-Za-z0-9])[!-~]{3,63}[!#-+\-/-:<-~])(?=[\"'”」]?(?:[ \t,.;。、)입이로です]|$))", re.M), Category.ID),
    (re.compile(r"(?:\bPIN\b(?:[ ](?i:code|number|no\.?))?|(?i:пин-?код\w{0,2})|暗証番号|비밀번호|비번)" + _SEP + r"(\d{4,8})(?![\d-]|[ ]?(?:자리|桁|글자|자))"), Category.ID),
    (re.compile(r"(?:\b(?:CVV2?|CVC2?|CID)\b|(?i:security[ \t]code)|セキュリティコード|보안[ ]?코드|(?i:код[ ]безопасности))(?:[ ]?(?:번호|code))?" + _SEP + r"(\d{3,4})(?!\d)"), Category.ID),
    # Policies and cards
    (re.compile(r"(?i:полис(?:а|у|е|и|ом)?(?:[ \t]+(?:ОМС|ДМС|ОСАГО|пациента|пациентки|клиента|больного|застрахованного|страхователя|ребёнка|ребенка))*)(?:[ \t]*(?:№|N))?" + _SEP + r"((?:[А-ЯA-Z]{3}[ \t]?)?\d(?:[ \t-]?\d){9,15})(?!\d)"), Category.GOV_ID),
    (re.compile(r"(?i:карт(?:а|ы|е|у|ой)|card(?:[ \t]+(?:no\.?|number))?|카드(?:번호)?|カード(?:番号)?)(?:[ \t]*№)?" + _SEP +
                r"(\d{4}([ -]?)\d{4}\2\d{4}\2\d{4})(?!\d)"), Category.CREDIT_CARD),
    (re.compile(r"(?:계좌|입금|송금|이체)[^\n\d]{0,8}(?:신한|국민|우리|하나|농협|기업|카카오|토스|새마을|신협|우체국|수협|부산|대구|SC|씨티)[ ]?(\d{2,6}-\d{2,6}-\d{2,8}(?:-\d{1,3})?)(?![\d-])"), Category.BANK),
    (re.compile(r"(?:普通|当座|貯蓄)(?:預金|口座)?[ 　:：]?([0-9]{7})(?![0-9])"), Category.BANK),
    (re.compile(r"(?:患者|会員|社員|学籍|顧客|受付|予約)(?:ID|番号|コード|No\.?)[ 　:：]*((?=[A-Z0-9-]*[0-9][A-Z0-9-]*[0-9][A-Z0-9-]*[0-9])[A-Z0-9][A-Z0-9-]{2,14})(?![A-Za-z0-9])"), Category.ID),
    (re.compile(r"免許(?:証)?[ 　:：]*([0-9]{12})(?![0-9])"), Category.GOV_ID),
    (re.compile(r"(?<![A-Za-z0-9])([SHTR][0-9]{1,2}\.[0-9]{1,2}\.[0-9]{1,2})(?=[ 　]?(?:生|誕生))"), Category.DATE),
    (re.compile(r"(?:保険(?:証書?|加入|証券)?|証券|証書|(?i:insured))(?:の|番号|証書|確認|加入|も|は|[ 　:：、#])*(?:no\.?[ ]?)?([0-9]{8,10})(?![0-9-])"), Category.ID),
    # Account holders
    (re.compile(r"(?:口座名義人?|名義人?|フリガナ|ふりがな|カナ氏名)" + _SEP + r"([ァ-ヶー]{2,8}[ 　][ァ-ヶー]{2,8})(?![ァ-ヶー])"), Category.PERSON),
    (re.compile(r"(?<![ァ-ヶー])(?=[ァ-ヶー])((?![ァ-ヶー 　]{0,17}(?:シテン|ギンコウ|ホンテン))[ァ-ヶー]{2,8}[ 　]?[ァ-ヶー]{2,8})(?=[ 　]*(?:普通|当座)(?:預金)?[ 　]?[0-9]{7}(?![0-9]))"), Category.PERSON),
    (re.compile(r"(?:普通|当座)(?:預金)?[ 　]?[0-9]{7}[ 　]+(?:名義[ 　:：]*)?([ァ-ヶー]{2,8}[ 　]?[ァ-ヶー]{2,8})(?![ァ-ヶー一-龯])"), Category.PERSON),
    # Birthdays without a full date
    (re.compile(r"(?:생년월일|생일|출생일?)" + _SEP + r"(\d{2}[./-][ ]?\d{1,2}[./-][ ]?\d{1,2}|\d{6}|(?:\d{2,4}년[ ]?)?\d{1,2}월[ ]?\d{1,2}일)(?![\d.-])"), Category.DATE),
    (re.compile(r"(?<!\d)((?:19[3-9]\d|20[01]\d)년)(?=생(?:이|인|으로|입|[ \t.,)]|$))"), Category.DATE),
    (re.compile(r"(?:誕生日|生年月日)" + _SEP + r"((?:\d{2,4}[./年-][ ]?)?\d{1,2}[./月-][ ]?\d{1,2}日?)(?!\d)"), Category.DATE),
    (re.compile(r"(?i:birthday|date[ \t]+of[ \t]+birth|\bDOB\b|\bborn(?:[ \t]+on)?)" + _SEP +
                r"((?:\d{1,2}(?:st|nd|rd|th)?[ \t]+)?(?:January|February|March|April|May|June|July|August|September|October|November|December)"
                r"(?:[ \t]+\d{1,2}(?:st|nd|rd|th)?)?(?:,?[ \t]+(?:19|20)\d{2})?)(?![A-Za-z0-9])"), Category.DATE),
)


class LabelledValueDetector:
    name = "labelled"

    def detect(self, text: str) -> list[TextSpan]:
        return [TextSpan(start=m.start(1), end=m.end(1), text=m.group(1), category=category, confidence=0.9,
                         sources=[Source.STRUCTURE])
                for pattern, category in _RULES for m in pattern.finditer(text)
                if category is not Category.CREDIT_CARD or luhn_ok(m.group(1))]
