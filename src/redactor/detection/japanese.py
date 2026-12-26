"""Japanese contract rules: people, companies, addresses, dates, sums and numbers.

Active only in text with kana, so Hanja in Korean files and Chinese are left alone.
"""

from __future__ import annotations

import re

from redactor.detection.dates import classify_date
from redactor.detection.japanese_names import _FAMILY, _GIVEN, names_in_prose
from redactor.detection.unsearched import _CHINESE_ONLY
from redactor.models import Category, Source, TextSpan

# A single space between two Japanese characters: how a scan is read, not how it is written.
_JAPANESE = re.compile(r"[\u3041-\u30fe\u4e00-\u9fff々]")
_STRAY_GAP = re.compile(r"(?<=[\u3041-\u30fe\u4e00-\u9fff々0-9、。]) (?=[\u3041-\u30fe\u4e00-\u9fff々0-9、。])")
_KANA = re.compile(r"[\u3041-\u3096\u30a1-\u30fa]")
_HAN = "一-龯々〆ヶ"
_N = r"[0-9０-９〇一二三四五六七八九十百千]"

_PREFECTURE = (
    r"(?:北海道|東京都|京都府|大阪府|(?:青森|岩手|宮城|秋田|山形|福島|茨城|栃木|群馬|埼玉|千葉|神奈川|新潟|富山|"
    r"石川|福井|山梨|長野|岐阜|静岡|愛知|三重|滋賀|兵庫|奈良|和歌山|鳥取|島根|岡山|広島|山口|徳島|香川|愛媛|"
    r"高知|福岡|佐賀|長崎|熊本|大分|宮崎|鹿児島|沖縄)県)"
)
# Reading a scan leaves stray spaces inside words.
_BLOCK = rf"{_N}+(?:[ \t]?(?:丁[ \t]?目|番[ \t]?地|番|号|[-－ー‐−の])(?:[ \t]?{_N}+)?)*"
_ADDRESS = re.compile(
    rf"(?:(?:〒[ ]?\d{{3}}[-－]?|\d{{3}}[-－])\d{{4}}[ \t　]*)?{_PREFECTURE}[ \t　]*[{_HAN}ぁ-んァ-ヶー]{{1,8}}?[市区町村郡]"
    rf"[{_HAN}ぁ-んァ-ヶー \t　]{{0,16}}?{_BLOCK}"
    rf"(?:[ \t　]*[{_HAN}ァ-ヶーA-Za-z]{{2,16}}(?:ビル|マンション|ハイツ|荘|タワー|館))?"
    rf"(?:[ \t　]*[0-9０-９]+(?:階|号室|F))?"
)
# The prefecture is often left out: "札幌市中央区南三条西2丁目11番15号", "新宿区西新宿2-8-1".
_CITY_ADDRESS = re.compile(
    rf"(?:〒[ ]?\d{{3}}[-－]?\d{{4}}[ \t　]*)?(?<![{_HAN}])(?:[{_HAN}]{{1,4}}市(?:[{_HAN}]{{1,4}}区)?|[{_HAN}]{{2,4}}区)[{_HAN}ァ-ヶーの]{{1,12}}?"
    r"(?:(?:[0-9０-９]{1,2}|[一二三四五六七八九十]{1,2})丁目(?:[ 　]?[0-9０-９]{1,4}(?:番地?(?!目)|[-－‐−の]|号)?)*"
    r"|[0-9０-９]{1,4}番(?:地(?:の?[0-9０-９]{1,4})?|(?!目)(?:[0-9０-９]{1,4}号?)?)|[0-9０-９]{1,4}(?:[-－‐−][0-9０-９]{1,4}){1,3})"
    rf"(?:[ \t　]*[{_HAN}ァ-ヶーA-Za-z]{{2,16}}(?:ビル|マンション|ハイツ|荘|タワー|館|コーポ|アパート)|[ \t　]*(?:コーポ|ハイツ|メゾン|ハイム|パレス|レジデンス|サンハイツ|グラン|シャトー)[^\W\d_]{{0,12}}[ 　]?[0-9０-９]{{2,4}}(?![0-9０-９]))?(?:[ \t　]*[0-9０-９]+(?:階|号室|F))?"
)
_DATE = re.compile(
    r"(?<!\d)(?:(?:19|20)\d{2}|(?:昭和|平成|令和)(?:元|\d{1,2}))[ \t]*年[ \t]*\d{1,2}[ \t]*月(?:[ \t]*\d{1,2}[ \t]*日)?")
_BIRTH = re.compile(r"(?:生年月日|誕生日|生まれ)[^\n。]{0,4}$")
_AMOUNT = re.compile(
    r"(?:金[ \t]*)?[¥￥]?(?<![\d,.])\d{1,3}(?:,\d{3})+[ \t]*円|(?:金[ \t]*)?(?<![\d,.])\d+(?:万|億|千万|百万)?円"
    r"|金[ \t]*[一二三四五六七八九十百千万億壱弐参拾]+円")
_BANK = re.compile(
    rf"[{_HAN}ァ-ヶーぁ-ん]{{1,8}}(?:銀行|信用金庫|信用組合|信金)[ \t　]*(?:[{_HAN}ァ-ヶーぁ-ん]{{1,10}}支店[ \t　]*)?"
    r"(?:(?:普通|当座|貯蓄)(?:預金)?[ \t　]*)?(?:口座)?(?:番号)?[ \t　:：]*\d{6,8}(?!\d)")
_LABELED_ID = re.compile(
    r"(?:マイナンバー|個人番号|法人番号|(?:運転)?免許証?(?:の)?番号|旅券番号|パスポート番号|在留カード番号)"
    r"(?:は|が)?[ \t　:：]*第?([A-Z]{0,2}[0-9](?:[- ]?[0-9]){6,12}[A-Z]{0,2})(?![0-9])")
# Insurance and pension numbers are short, so only their own labels count.
_INSURED_ID = re.compile(
    r"(?:被保険者|保険者|受給者|基礎年金|年金|雇用保険)(?:証)?番号[ \t　:：は]*([0-9][0-9-]{3,13}[0-9])(?![0-9])"
    r"|(?:保険証|資格確認書)[^\n。]{0,8}?記号[ \t　:：は]*([0-9]{2,8})(?![0-9])")
_INSURED_NUMBER = re.compile(r"記号[ \t　:：は]*[0-9]{2,8}[ \t　、,・]*番号[ \t　:：は]*([0-9]{1,8})(?![0-9])")
_COURT = re.compile(rf"[{_HAN}]{{2,4}}(?:地方|高等|簡易|家庭)裁判所")

_FORM = (
    r"(?:株式会社|有限会社|合同会社|合名会社|合資会社|弁護士法人|税理士法人|監査法人|医療法人(?:社団|財団)?|学校法人|"
    r"社会福祉法人|特定非営利活動法人|(?:一般|公益)(?:社団|財団)法人)"
)
_NAME_RUN = rf"[{_HAN}ァ-ヶーA-Za-z0-9ぁ-ん・&]{{2,20}}"
_ORG_BEFORE = re.compile(rf"{_FORM}[ \t　]?({_NAME_RUN})")
_ORG_AFTER = re.compile(rf"(?<![{_HAN}ァ-ヶー])([{_HAN}ァ-ヶーA-Za-z・]{{2,15}}){_FORM}(?=[様殿宛]|御中|代表|名義|本社|本店|支店|担当|側|製|内|(?![{_HAN}ァ-ヶー]))")

# Words that stand beside each other in headings and tables but name no one.
_NOT_A_NAME = frozenset(
    "利用者 氏名 名前 電話 番号 住所 担当 部署 所属 役職 備考 項目 金額 数量 単価 合計 日付 期間 契約 契約書 業務 委託 会社 銀行 "
    "支店 口座 普通 当座 甲 乙 丙 本書 別紙 記載 署名 捺印 押印 印 代表 取締役 代表取締役 社長 部長 課長 弁護士 目的 条件 "
    "第一 第二 第三 年 月 日 以上 以下 上記 下記 資料 内容 確認 作成 提出 承認 連絡 連絡先 責任者 担当者 会議 報告 請求 請求書 "
    "見積 納品 注文 商品 製品 仕様 管理 機密 秘密 保持 情報 個人 法人 東京 大阪 京都 日本 本社 本店 御中 各位 男 女 性別 年齢 "
    "職業 国籍 本籍 続柄 勤務先 血液型 携帯 自宅 学歴 職歴 資格 趣味 特技 郵便 緊急 緊急連絡先 世帯主 配偶者 生年月日 "
    "総務 営業 経理 人事 法務 広報 企画 開発 製造 品質 物流 倉庫 購買 技術 施設 警備 清掃 夜勤 日勤 完了 不在 後日 本日 明日 昨日 全員 当番 交代 窓口 "
    "号室 車検 所有者 生徒 児童 園児 患者 主治医 振込 受付 宛先 送付先 届先 欠席 早退 遅刻 対応 予約 至急 依頼 免許 保険 血圧 体温 来院 入院 退院 転院 家族 本人 母親 父親 夫 妻 "
    "区分 種別 状況 結果 理由 対象 場所 時間 時刻 開始 終了 有効 無効 必須 任意 合意 条項 規定 附則 総則 定義 支払 売上 費用 消費税 振込先 小計 総額 税込 税抜 税率 源泉 控除 手当 給与 賞与 残高 入金 出金 摘要 科目 借方 貸方 明細 領収書 納品書 見積書 履歴書 診断書 証明書 申請書 届出書 委任状 誓約書 同意書 現住所 本籍地 発注先 発注元 分離性 本契約 本規約 本条 両当事者 可分性 完全性 機密性 管轄 準拠法".split())
_NAME_WORD = rf"[{_HAN}]{{1,3}}"
_HONORIFIC = r"(?:さん|様|氏(?!名)|殿|先生|弁護士|税理士|会計士|司法書士|医師|社長|部長|課長|係長|取締役)"
_ROLES = ("賃借人", "賃貸人", "保証人", "委託者", "受託者", "売主", "買主", "担当者", "担当", "代表者", "取締役", "弁護士", "氏名", "患者")
_NAME_START = rf"(?:(?<![{_HAN}])|" + "|".join(f"(?<={role})" for role in _ROLES) + ")"
# Lookaheads, so that "担当 梶原 千景" is also tried from its second word.
_FULL_NAME = re.compile(rf"{_NAME_START}(?=({_NAME_WORD})(?:[ 　]|\n(?={_NAME_WORD}{_HONORIFIC}))({_NAME_WORD})(?![{_HAN}]))")
_FULL_NAME_TITLED = re.compile(rf"{_NAME_START}(?=({_NAME_WORD})[ 　\n]([{_HAN}]\n?[{_HAN}]{{0,2}}?)(?={_HONORIFIC}))")
_LABELED_NAME = re.compile(
    rf"(?:氏名|名前|担当者?|代表者|代表取締役|責任者|連絡先|委託者|受託者|賃貸人|賃借人|売主|買主|患者|申請者|署名)"
    rf"[ \t　]*[:：][ \t　]*([{_HAN}ぁ-んァ-ヶー]{{2,8}}(?:[ 　][{_HAN}ぁ-んァ-ヶー]{{1,4}})?)(?=[ \t　]*(?:$|[\n(（、。,]))", re.M)
_SURNAME_TITLED = re.compile(rf"(?<![{_HAN}ァ-ヶー])([{_HAN}]{{2,5}})(?=さん|様|氏(?!名)|殿|くん|ちゃん)")
_NOT_A_SURNAME = frozenset("子様 坊 赤 皆 皆々 客 奥 旦那 神 王 仏 貴 同 両 各 某 諸 患者 学生 子供 社員 店員 先方 相手 担当 会員 業者 仕 有".split())
# A contract party that is a person: "…と東雲蒼介(以下「乙」という)".
_PARTY = re.compile(rf"(?<=[と、])([{_HAN}]{{1,3}}[ 　]?[{_HAN}]{{1,3}})(?=[ 　]?[（(]以下[ 　]?[「『\"“][ 　]?[甲乙丙丁])")
# Family and given name run together, two characters each: "久遠理沙弁護士が", "担当 梶原千景".
_SOLID_NAME = re.compile(
    rf"(?<![{_HAN}])([{_HAN}]{{2}})([{_HAN}]{{2}})(?=弁護士|税理士|会計士|司法書士|医師|先生)"
    rf"|(?:担当者?|責任者|保証人|代表者|氏名)[ 　]*[:：]?[ 　]*([{_HAN}]{{2}})([{_HAN}]{{2}})(?=[ 　]*(?:$|[\n/／(（]))", re.M)
_CITIES = frozenset("札幌 仙台 横浜 川崎 名古屋 神戸 福岡 博多 広島 千葉 埼玉 静岡 新潟 金沢 岡山 熊本 鹿児島 那覇 沖縄 奈良 新宿 渋谷 品川 上野 池袋 成田 羽田 梅田 難波 "
                    "現在 当日 翌日 初日 最終 最初 最後 午前 午後 先月 今月 来月 昨年 今年 来年".split())
# A message or a job sheet: "from 設楽 to 楠本"
_FROM_TO = re.compile(rf"(?<![A-Za-z])(?i:from)[ 　]?[:：]?[ 　]?([{_HAN}]{{2,4}})[ 　]?[/／,、|]?[ 　]*(?<![A-Za-z])(?i:to)[ 　]?[:：]?[ 　]?([{_HAN}]{{2,4}})(?![{_HAN}])")
# "担当:設楽", "主治医 御手洗先生"
_LABELLED_SURNAME = re.compile(
    rf"(?:担当者?|主治医|患者名?|受付者?|記入者|記録者|所有者|名義人?|申込者|契約者|氏名|名前|お?届け先|宛先|差出人|届出人|保護者|生徒|園児|報告者|対応者)[ 　]?[:：][ 　]?([{_HAN}]{{2,4}})(?=[ 　]*(?:[/／、,(（\n]|$))"
    rf"|(?:主治医|担当医|医師|担任|顧問|講師)[ 　:：]([{_HAN}]{{1,4}})(?=先生)")
_KATAKANA_NAME = re.compile(rf"(?<![ァ-ヶー])([ァ-ヶー]{{2,10}}[・＝][ァ-ヶー]{{2,12}}(?:[・＝][ァ-ヶー]{{2,12}})?)(?={_HONORIFIC})")


def _span(text: str, start: int, end: int, category: Category, confidence: float) -> TextSpan:
    return TextSpan(start=start, end=end, text=text[start:end], category=category,
                    confidence=confidence, sources=[Source.REGEX])


def _company_name(text: str, run: str, after: str) -> str:
    """Cut a run of name characters where a particle ends the company's name.

    "あかつきの久遠" ends before の. と also joins two parties, but inside a hiragana
    name ("みなと灯台") it is a syllable, so it counts only after kanji or katakana.
    """
    for i in range(2, len(run)):
        ch, before = run[i], run[i - 1]
        following = run[i + 1] if i + 1 < len(run) else after
        kana_before = "ぁ" <= before <= "ん"
        if ch in "のはがをにへで" and not "ぁ" <= following <= "ん":
            return run[:i]
        if ch in "のはがをにへでともや" and not kana_before:
            return run[:i]
    return run


# Forms, cards and address labels are often written without a single kana.
_JAPANESE_ONLY = re.compile(
    r"株式会社|有限会社|合同会社|氏名|生年月日|番号|連絡先|勤務先|申込|受付|〒|[0-9０-９一二三四五六七八九十]丁目|番地|御中|平成|令和|昭和|[々辺沢桜浜駅竜黒鉄塚畑榊峠畠笹込働円様]|東京都|北海道|(?:大阪|京都)府|"
    r"(?:青森|岩手|宮城|秋田|山形|福島|茨城|栃木|群馬|埼玉|千葉|神奈川|新潟|富山|石川|福井|山梨|長野|岐阜|静岡|愛知|三重|滋賀|兵庫|奈良|和歌山|鳥取|島根|岡山|広島|山口|徳島|香川|愛媛|高知|福岡|佐賀|長崎|熊本|大分|宮崎|鹿児島|沖縄)県")
_JAPANESE_NAME = re.compile(
    rf"(?:患者|担当者?|代表者?|代表取締役|社長|部長|課長|様)?(?<![ 　]{{3}})[ 　:：]{{0,3}}(?<![{_HAN}])(?=[{_HAN}]{{2}})(?:{_FAMILY})(?:[ 　][{_HAN}]{{1,3}}|[{_GIVEN}]{{2}}|[{_GIVEN}][夫雄郎])(?![{_HAN}])")


_TWO_CHARACTERS = re.compile(
    rf"(?<![{_HAN}ァ-ヶー0-9])((?:南|原|堀|堤|岸|星|東|林|森|楠|橘|牧|舘|菅|辻|関|泉|畑|谷|西|北|沖|島|城|平|柳|桂|桜|梶|榊|峰|浜|湊|滝|窪|脇|萩|葛|角|金)[ 　](?![一二三四五六七八九十口町村市区])[{_GIVEN}])(?=(?:が|は|を|に|の|と|から|へ|さん|様|氏|くん|ちゃん|先生)|[、。（(]|[ \t　]*(?:\n|$))")


def is_japanese(text: str) -> bool:
    if _KANA.search(text):
        return True
    if len(set(text) & _CHINESE_ONLY) >= 3:
        return False
    return bool(_JAPANESE_ONLY.search(text) or _JAPANESE_NAME.search(text))


class JapaneseDetector:
    name = "japanese"

    def detect(self, text: str) -> list[TextSpan]:
        if not is_japanese(text):
            return []
        gaps = [m.start() for m in _STRAY_GAP.finditer(text)]
        if len(gaps) < 0.15 * len(_JAPANESE.findall(text)):
            return self._read(text, spaced=False)
        # A scan: read it again with the stray spaces taken out.
        dropped = set(gaps)
        at = [i for i in range(len(text)) if i not in dropped]
        out = self._read(text, spaced=True)
        for s in self._read("".join(text[i] for i in at), spaced=False):
            start, end = at[s.start], at[s.end - 1] + 1
            out.append(s.model_copy(update={"start": start, "end": end, "text": text[start:end]}))
        return out

    def _read(self, text: str, *, spaced: bool) -> list[TextSpan]:
        out: list[TextSpan] = []
        for pattern, category, confidence in (
            (_ADDRESS, Category.ADDRESS, 0.95), (_CITY_ADDRESS, Category.ADDRESS, 0.9), (_AMOUNT, Category.AMOUNT, 0.95), (_BANK, Category.BANK, 0.95),
            (_COURT, Category.JURISDICTION, 0.9),
        ):
            out.extend(_span(text, *m.span(), category, confidence) for m in pattern.finditer(text))
        out.extend(_span(text, *m.span(1), Category.GOV_ID, 0.97) for m in _LABELED_ID.finditer(text))
        out.extend(_span(text, *m.span(m.lastindex), Category.GOV_ID, 0.95) for m in _INSURED_ID.finditer(text))
        out.extend(_span(text, *m.span(1), Category.GOV_ID, 0.95) for m in _INSURED_NUMBER.finditer(text))
        for m in _DATE.finditer(text):
            birth = _BIRTH.search(text[max(0, m.start() - 12):m.start()])
            category = Category.DATE if birth else classify_date(text, *m.span())
            if not birth and category is Category.DATE:
                category = Category.DATE_OPERATIVE
            out.append(_span(text, *m.span(), category, 0.95))

        companies: list[tuple[int, int]] = []
        for m in _ORG_BEFORE.finditer(text):
            name = _company_name(text, m.group(1), text[m.end():m.end() + 1])
            if re.fullmatch(r"(?:とは|という|として).*|(?:名義|宛|側|内|製|本社|本店)(?:[はがをにのでとへもや].*)?", name):
                continue
            if re.fullmatch(r"[はがをにのでとへもや][ぁ-ん]*", name):  # "株式会社とは": the word itself
                continue
            # "若竹物流株式会社の堀内 誠": the name stood before the legal form.
            if re.match(rf"[はがをにのでとへもや][{_HAN}ァ-ヶ]", name):
                continue
            companies.append((m.start(), m.start(1) + len(name)))
        companies += [m.span() for m in _ORG_AFTER.finditer(text)]
        out.extend(_span(text, a, b, Category.ORG, 0.95) for a, b in companies)

        surnames: set[str] = set()

        def person(start: int, end: int, confidence: float) -> None:
            if any(a < end and start < b for a, b in companies) or re.search("カタカナ|フリガナ|ヒラガナ|特別|業者|[営総人経開技]業?[務事理発術]?部[ 　]主任", text[start:end]):
                return
            out.append(_span(text, start, end, Category.PERSON, confidence))

        for pattern in (_FULL_NAME, _FULL_NAME_TITLED):
            for m in pattern.finditer(text):
                family, given = m.group(1), m.group(2).replace("\n", "")
                if family + given in _NOT_A_NAME or re.fullmatch(_HONORIFIC, family + given):
                    continue
                if spaced and min(len(family), len(given)) < 2:
                    continue
                if {family, given} & _NOT_A_NAME or "様" in family + given or len(family + given) < 3 or set(family + given) <= set("一二三四五六七八九十"):
                    continue
                person(m.start(1), m.end(2), 0.85)
                if len(family) >= 2:
                    surnames.add(family)
        for m in _PARTY.finditer(text):
            name = re.sub(r"\s", "", m.group(1))
            if 3 <= len(name) <= 5 and name not in _NOT_A_NAME and not re.search(
                    r"会社|法人|組合|契約|業務|[書法県市区町村店社者物費金料権日月年所品等地]$", name):
                person(*m.span(1), 0.8)
                family = m.group(1).split()[0] if len(m.group(1).split()) > 1 else name[:2]
                if len(family) >= 2:
                    surnames.add(family)
        for m in _LABELED_NAME.finditer(text):
            if m.group(1) not in _NOT_A_NAME and not re.search(_FORM, m.group(1)):
                person(*m.span(1), 0.85)
        for m in _SOLID_NAME.finditer(text):
            first = 1 if m.group(1) else 3
            family, given = m.group(first), m.group(first + 1)
            if not {family, given} & _NOT_A_NAME and given[-1] not in "部課係長員者室店社所":
                person(m.start(first), m.end(first + 1), 0.8)
                surnames.add(family)
        for m in _KATAKANA_NAME.finditer(text):
            person(*m.span(1), 0.85)
        for m in _SURNAME_TITLED.finditer(text):
            if m.group(1) not in _NOT_A_SURNAME and m.group(1) not in _NOT_A_NAME:
                person(*m.span(1), 0.8)
        for m in _FROM_TO.finditer(text):
            for group in (1, 2):
                name = m.group(group)
                if name not in _NOT_A_SURNAME | _NOT_A_NAME | _CITIES and name[-1] not in "部課室係店社局所科班署省庁校院駅港市区町村県府都道国":
                    person(*m.span(group), 0.75)
        for m in _LABELLED_SURNAME.finditer(text):
            name = m.group(1) or m.group(2)
            if name not in _NOT_A_SURNAME | _NOT_A_NAME and name[-1] not in "部課室係店社局所科班署省庁校院員者名中済未別":
                person(*m.span(1 if m.group(1) else 2), 0.8)
        # "原 健": two single characters are a name only where nobody puts a stray space.
        if not spaced:
            for m in _TWO_CHARACTERS.finditer(text):
                person(*m.span(1), 0.8)
        for start, end, family in names_in_prose(text):
            person(start, end, 0.8)
            if len(family) >= 2 and end - start > len(family):
                surnames.add(family)
        for family in surnames:
            for m in re.finditer(rf"(?<![{_HAN}]){re.escape(family)}(?![{_HAN}])", text):
                person(*m.span(), 0.8)
        return out
