"""Names and numbers that earlier rules passed over, and ordinary text that must stay clear."""
import re

import pytest

from redactor.detection.engine import build_engine

ENGINE = build_engine("deterministic")
LABEL = re.compile(r"\[\[(.*?)\]\]", re.S)

FOUND = [
    "빨리 좀!! [[황보민]]한테도 연락 온거 같은데. 지금 [[유준성]]한테 말함. 현장에서 [[신유승]]을 불러 확인 요청함.",
    "契約者番号 [[68847288]] の支払いが未完了です。",
    "Отработка по [[9446 8058 0835 9904]]. Срочно!",
    "[[Margaret Kearney]] - [[12078573]].\nThe order [[12078573]] is late.",
    "Написали [[Ивану Ивановичу]] на почту.",
    "오늘 (주)해든물산 물량 처리함. [[신명준]] 전달 완료. [[신명준]] 배송지 확인.",
    "I left a note for [[finch.moor05]]. I tried to call.\n[[finch.moor05]] - contact.",
    "Checked the records, record: [[91132191]], and confirmed it.",
    "아이디(handle): [[river_5453]]",
    "Политика/номер: [[6512 0921 2784 9353]]",
    "Передать [[Ивану Ивановичу]] документы.",
    # Names made of ordinary words, and names right after a word that opens the sentence
    "[[Hope Banks]] called again about the refund. Please forward this to [[Joy Frost]] before noon.",
    "We agreed that [[Bill Pope]] would pay half. [[Rose Field]]'s flat was flooded.",
    "Вчера [[Иван Мороз]] приходил в офис. Передайте это [[Гульнара Ахметова]], пожалуйста.",
    "Мы решили, что [[Нино Беридзе]] заплатит половину. Сегодня [[Анна Заяц]] звонила.",
    "昨日[[森大輔]]に会った。[[原 健]]から電話があった。[[岸明日香]]の部屋が浸水した。",
    # Japanese without a single kana: forms, cards, address labels
    "患者：[[小野 俊一]]（45歳）",
    "担当：[[高橋 美咲]]（内線204）",
    "[[株式会社青空商事]]\n営業部 部長\n[[佐藤 健一]]\n[[〒106-0032 東京都港区六本木6丁目10番1号]]\nTEL [[03-1234-5678]]",
    "履歴書\n氏名 [[山本 誠]]\n生年月日 [[平成3年4月5日]]\n現住所 [[大阪府大阪市北区梅田1丁目2番3号]]\n電話 [[080-9876-5432]]",
    # Given names without a title or a role beside them
    "근데 [[최영준]] 배송 쪽에서 연락 옴. [[최영준]] 분이 물건이 좀 찌그러졌다고.",
    "강은 그대로다. 그거 [[강은재]]한테도 말해줘. [[강은재]]는 이미 알고 있어.",
    "어제 [[김동준]] 만났고 [[박민기]]도 왔다. [[윤재형]] 말로는 [[한경훈]]이 늦는대.",
    # Account names
    "Reach me with the handle [[oak.jay50]].\n7179 / [[oak.jay50]]",
    "인스타 아이디 좀 알려줘 [[river_0560]] 이거 맞음? 보고자: [[river_7060]]\n[[mint_4276]] 확인 좀",
    "policy: [[2227 1981 8598 5335]]\nполис: [[6805 5190 1473 2576]]\nСроки по [[6805 5190 1473 2576]] срочно",
    "患者：[[小野 俊一]]（[[83836129]]） 保険証確認。[[61748761]]",
    "お支払いは[[銀河精機株式会社]]名義での請求。発注先は[[株式会社内田洋行]]。",
    "빨리 와 지금 [[주식회사 해든바이오]] 앞인데 사람들 다 기다려",
    "The details from [[Olumide Adeyemi]]. He hasn't replied.",
    # Rare surnames: the word list says these are not words
    "담당자 [[산창환]]은 접수했다. 의뢰인 [[탕병연]]을 대리하여 매수인 [[모재기]]의 서류를 냈다. 담당 변호사 [[량재범]]을 만났다.",
    "[[순인은]]: 데이터 없어요?\n[[망절예환]]: 네, 없습니다.\n[[순인은]]: 아, 그렇군요.",
    # Plates by shape, record numbers, and the same number again without its label
    "id: [[dal_1382]] 확인. handle: [[gom_8731]]. [10/25] 09:00 [[권오현]] 예약 취소",
    "СНИЛС там [[706-113-879 94]], машину [[М567РВ 99]]? номер полиси [[6287 7592 5000 0077]]",
    "Update for [[JM25 WNZ]]. Re: Record [[52984033]]. Please check [[52984033]] again.",
    "주민번호 [[870314-1234567]] 이고 다시 [[8703141234567]] 확인. MRN [[00482913]], later 00482913-B and [[00482913]].",
    "保険加入確認：[[01440079]]。insured: [[67233958]] ってこと。",
    # Passwords, PINs and card security codes
    'PIN: [[4471]], password: [[Mokoena!88]]. The Wi-Fi password is "[[Tr0ub4dor&3]]".',
    "카드 끝자리 확인, CVC [[331]]. 비밀번호: [[mokoena!88]] 와이파이 비번 : [[kopi2024!]] 입니다",
    "暗証番号 [[4471]]、パスワード: [[Takanashi88]]。Пароль: [[Mokoena!88]], пин-код [[4471]]",
    "Tenants: [[Thandiwe Mokoena]] & [[Bjarne Skúlason]], jointly.",
    "바쁘시겠지만 [[주식회사 해든바이오]] 측에서 확인 바랍니다. 그 후 협의하여 [[주식회사 한빛테크]] 앞으로 보냈고다.",
    # Addresses with a shortened street, message headers, masked numbers
    "She lives at [[14 Priory Ave., Bath]], near the park. Post it to [[7 St. Mary's Rd., Flat 3, Bristol BS1 4DJ]] today.",
    "Yesterday [[Oluwaseun]] was admitted to hospital. We heard that [[Priyanka]] had resigned.",
    "from: [[設楽]] / to: [[楠本]] よろしく。[[堀内]]→[[楠本]] 確認お願いします。",
    "お届け先 [[〒1660003 杉並区高円寺南2-3-4]] まで。[[ホリウチマコト]] 普通[[1234567]]",
    "민증 [[900101-1******]] 사본, 공동현관 [[#1234*]] 누르세요.",
    # Untidy notes
    "연락함 [[01012345678]], 집전화 [[02)345-6789]], 연락처 : [[010 . 3333 . 4444]]",
    "접수자 : [[이 은 서]]   연락처 없음. [[지훈]]씨한테 물어봐. [[하은]]이 번호 뭐였지? 계좌 신한 [[110-123-456789]]",
    "302号室 [[堀内マコト]]様へTEL済 [[09012345678]]。担当:[[設楽]] / 患者ID [[00482913]] / 主治医 [[御手洗]]先生",
    "車検 [[品川300あ1234]] 所有者 [[蛯名 大輔]]。[[S62.3.14]]生 免許 [[301234567890]] 渋谷 普通[[1234567]]",
    # Medical notes, forms and tickets in English
    "Pt: [[OKONKWO, Imogen]] (F, 42) MRN [[00482913]]. Seen by Dr [[T. Marchetti]], mobile [[07700 900123]].",
    "Employee no. [[48213]], Student ID [[20231187]], UTR [[12345 67890]], Claim ref [[CLM/2024/00917]], a/c [[73061284]].",
    "Driving licence: [[THIST862140W99AB]]. Write to [[imogen [at] mailbox [dot] example]] please.",
    "\"I never met her,\" said [[Pemberton]]. Booking ref [[X7KQ2P]], passenger [[QUIGLEY/SAOIRSE]] MS",
    "직원 [[순일성]]의 신분증을 확인했다. 보행자 [[준은웅]]의 연락처. 로그인 정보: [[goldenmoon51]]",
    "[[eaglewild1803]]로 로그인하시면 됩니다. 보험 관리 번호 [[58579925234]]",
    # Given names that are native Korean words, also behind a rare surname
    "안녕하세요, [[노여름]]입니다. [[동노을]] 님과 [[시다온]]은 함께 왔다. [[감하람]] 아이의 생활을 말씀드린다.",
    "[[변여름]]과 [[길동석]]이 결혼한다. [[박강산]] 지원자는 합격했다. [[상지안]]이 보증한다. [[김정은]]이 말했다.",
    # Values only their label makes private
    "Login: [[tmarchetti88]], instagram [[@tess.marchetti]]. Vehicle registration [[LK19 XDP]], VIN [[1HGCM82633A004352]].",
    "생년월일 [[87.03.14]], 생일은 [[3월 14일]]이고 [[1987년]]생이다.",
    "口座名義 [[ホリウチ マコト]]、車は [[品川 300 あ 12-34]]、LINE ID: [[mako_h87]]",
    "Госномер [[А123ВС 77]], полис ОМС [[7700 1234 5678 9012]], карта [[2200 7001 2345 6781]], телеграм [[@gordeev_t]].",
    "Данные пациента: [[87 07 162305]].",
    # A Russian surname alone, beside something only a person does
    "[[Ильина]] сказала, что [[Гордеев]] не придёт. Позвоните [[Гордееву]] завтра.",
    "Договор подписали [[Гордеев]] и [[Ильина]].",
    # Numbers with their own labels, a Korean address in English, a relative's first name
    "NI number [[QQ 12 34 56 C]] is on file.",
    "保険証の記号 [[1234]] 番号 [[567890]]。被保険者番号 [[12345678]]。",
    "[[Room 1204, 88 Teheran-ro, Gangnam-gu, Seoul 06164]]",
    "Her daughter [[Isolde]] (7) came. My late mother, [[Bronwen]], owned it.",
    "[[정]] 과장이 확인했다.",
    "[[권하윤]]([[Hayoon Kwon]]), [[이은혜]]([[Grace Lee]]), [[민서윤]] ([[Seo Yun Min]])이 참석했다.",
    # Chats and e-mails: first names and a surname with a rank
    "[[김]] 과장님, 어제 말한 건입니다. [[영숙]]이 엄마가 전화했어요. [[지훈]]아, 고마워. [[박]] 원장에게 물어보세요.",
    "弟の[[翔太]]くんが来ました。運転免許証番号 第[[301234567890]]号です。",
    # The cell under a known person, and a firm in the cell after one
    "Witness\nEmployer\nPhone\n[[Wendell Tsukamoto]]\nLarkspur Freight, Inc.\n218-555-0119\n[[Yusra Benhaddou]]\nSt. Aldhelm Medical Center\n(612) 555-0173\n",
    "[[표지훈]]이 연락하였다. 회의에는 [[오세영]]과 [[강민규]]가 참석했다.",
    "[[北斗商事株式会社]]様、この度はご予約ありがとうございます。",
    "若竹物流株式会社の[[堀内 誠]]です。[[真鍋美羽]]は、[[札幌市中央区南三条西2丁目11番15号]]に居住しております。",
    "[[서재혁]] 환자분께 안내드립니다. 문의는 [[홍태주]] 상담원분께 해 주세요.",
    "Проживает: [[г. Казань, ул. Баумана, д. 40, кв. 154]]. Указал дату рождения [[09.10.1990]].",
    "[[곽서준]], [[방상철]], [[전종필]]은 동의한다. 현금은 농협 [[142-177436]] 계좌에 있다.",
    # Japanese names in running text, without a space or a label
    "入社する[[佐藤悠斗]]は、本社において、[[宮下誠]]の指揮の下で業務に従事する。[[佐藤悠斗]]は規程を遵守する。",
    "看護師[[佐々木美里]]が対応し、[[森健太郎]]と[[林さくら]]さんは欠席した。",
    "[[반도하]]는 라이선시를 대표한다. 담당은 [[설윤재]] (Seol Yunjae 이다.",
    "주소는 [[강원도 동해시 장밭길 11(만우동)]]이며, 본점은 [[세종특별자치시 한누리대로 2130]]이다.",
    "본인은 [[수원시 영통구 광교중앙로 140]]에 거주한다. 토지는 [[서울 강남구 역삼동 737번지]]이다.",
    "신청인은 [[용인시 수지구 풍덕천로 119, 래미안아파트 103동 1204호]]로 이사하였다.",
    "서약자 [[나은서]]는 재직 중이다. 진술인 [[류민지]]의 연락처를 확인한다.",
    # How Korean letters, forms and chats name people (wording after K-PII-Bench)
    "[안내]\n환자 [[주연혜]]님, 다음 진료는 예약제입니다. [[송명용]] 님, 귀하께서 제출하신 서류입니다.",
    "보낸 사람: [[해소주]]\n받는 사람: [[이순선]]\n제목: 채용 절차",
    "제 성함은 [[사공기모]]입니다. 명의자 성함은 [[왕만자]]이며, 확인 부탁드립니다.",
    "예약자: [[미시나]]\n고객명: [[나지웅]]\n요청자: [[빙예상]]",
    "수신: [[양미웅]] 귀하\n담당 변호사 [[쾌은용]]입니다. 피고 [[임상엽]]은 원고에게 지급한다.",
    "[[탄나선]]: 네, 확인했습니다.\n[[목선하]]: 감사합니다.\n[[탄나선]]: 내일 뵙겠습니다.",
    "본인 확인을 위해 [[870927-3655627]]으로 조회했습니다. 여권 번호는 [[PM9212303]]입니다.",
    "차량 번호 [[528거 2132]]와 [[경북 17저 3993]] 차량. 카드 [[4808 9555 4614 4795]] 결제 예정.",
    "건강보험 번호 [[78522115871]]번이고 아이디는 [[silentlake5663]]입니다. 생년월일은 [[71년 12월 18일]]입니다.",
    "보증인 [[김지원]]은 채무자와 연대하여 책임을 진다.",
    "성명: [[최정원]]",
    "대표이사 [[옹기린]]이 서명하고, 실무 담당자는 [[류다온]]이다.",
    "보호자 [[감태윤]]에게 진단서를 교부하였다.",
    "비상연락처는 [[하윤슬]], [[010-7745-3310]]이다.",
    "급여는 기업은행 [[042-118835-01-017]]로 지급한다.",
    "사업자등록번호는 [[417-86-20935]]이다.",
    "환자는 [[새벽숲의원]]에서 진료를 받았다.",
    "本書は[[弁護士法人あかつき]]の[[久遠理沙]]弁護士が確認した。\n担当 [[梶原千景]]",
    # A particle written onto the value
    "여권은 passport number [[K82019345]]이며 IBAN [[DE89 3704 0044 0532 0130 00]]으로 송금한다.",
    "카드번호는 [[4242-4242-4242-4242]]로 한다.",
    # Korean cues
    "발주처 담당자는 [[맹서율]]이며 수행사 책임자는 [[독고현]]입니다.",
    "비상 연락 담당자는 [[피서\n연]]이고, 인계자는 [[옥다\n솔]]이라고 기재되어 있다.",
    "주치의 [[제갈민아]]에게서 동의를 받았다. 배우자 [[천이든]]의 동의도 받았다.",
    "[[편도윤]] 영업부장이 [[어수빈]] 팀장에게 결과를 보고하였다.",
    "담당 [[인해솔]] / 051-332-8871",
    "관할은 [[대구고등법원]]으로 하며 계약번호 [[KX-24-77810]]을 따른다.",
    "주소는 [[전북특별자치도 전주시 완산구 홍산로 245]]이다.",
    "입금은 토스뱅크 [[1000-2345-6789]]로 한다. [[푸른들판한의원]]은 휴진한다.",
    "공급자는 [[Brackenridge Tools 유한회사]]이다.",
    # Russian
    "в лице директора [[Пахомова Игоря Львовича]] и [[Дарья Сухорукова]] заключили договор.",
    "Ключи переданы [[Сухоруковой]]. Дарья Сухорукова и [[Н. В. Белоусов]] согласны.",
    "Плата [[85 000 руб.]], залог [[170 000 (сто семьдесят тысяч) рублей]].",
    "Паспорт серия [[4515 № 902341]], ИНН [[500100732259]], тел. [[8 (911) 555-02-19]].",
    "See the statement of [[Yusra Benhaddou]] dated May 2, 2026.",
    # Japanese
    "賃貸人[[有限会社北斗不動産]]と賃借人[[葛西 陽太]]は契約する。[[葛西]]様に通知する。",
    "[[株式会社みなと灯台]](以下「甲」という)と弁護士法人[[あかつき]]の[[久遠 理沙]]弁護士",
    "所在地は[[東京都世田谷区桜新町三丁目5番12号]]、賃料は[[128,000円]]、敷金は[[25万円]]。",
    "[[横浜信用金庫 青葉支店 普通 0293847]] 生年月日は[[平成7年9月21日]] マイナンバー[[123456789018]]",
    "紛争は[[東京地方裁判所]]で解決する。[[マリア・サントス]]さんが通訳した。",
    "所在地は[[神奈川県鎌倉市 由比 ガ浜 二 丁目 14 番 8 号]]です。",
    "乙 の 住所 は [[神奈 川 県 鎌倉 市 由比 ガ 浜 二 丁目 14 番 8 号]] 、 [[鷹取 美 咲]] 様 に 写し を 送付 する 。",
    "1. 株 式 会 社 み な と 灯 台 (以下 「 甲 」 と いう ) と [[東雲 薦 介]] (以下 「 乙 」 と いう ) は 、 次 の と お り 契約 する 。",
    # English
    "He receives [[forty-two thousand five hundred dollars]]. His driver's license number is [[K400-2211-9038]].",
]

CLEAR = [
    "[상황보고서]\n신고접수: 접수됨\n현장출동: 112 순찰차량\n조사자: [본인]\n담당자: 성함이랑 연락처 확인해주셔야 해요\n담당자: 확인했습니다.\n담당자: 해결되면 연락드리겠습니다.",
    "담당자 확인됨. 계좌 정보 추가 (이체용)\n시설 이용 안내\n본 시설은 안전하다. 고인께서 남기신 말씀. 아직 확인 전이신 것 같아요.",
    "当ジムは、利用者様の安全と快適な環境を守ります。",
    "Run hashlib.sha256 on package.module12.py and see chapter.section12, test.support22 or python.version39.",
    "Drive to Rose Street and then to Hope Church. We pay by Bill Payment. From April Fools to May Day.",
    "If Will Call is open, collect tickets. With Grant Funding we can. Austin Texas is hot. Copy to Ed Tech.",
    "昨日東京に行った。今日林業の話。昨日森の中で。本日原因を調査。東 の方角。先日中野駅で。顧客森林組合。",
    "請求書 御中 金額 合計 数量 単価 消費税 振込先 銀行 口座番号",
    "大韓民國 憲法 第一條 高麗大學校 法學 博士",
    "契約書 賃貸人 賃借人 目的 期間 解除 管轄 裁判所",
    # Shapes that code and prose share with account names, cards, phones and firms
    "login is required. handle errors with try2 again. run test_1234, http_404, python_312, commit_2024 and sqlite_1000",
    "파일 error_404 오류. step_1000 파일을 연다. Years 2019 2020 2021 2022. Table 1000 2000 3000 4000 5000.",
    "株式会社内の規定。株式会社とは何か。患者数（123456）。SNILS. TODO. 전화 부탁. xxxx",
    "A message from Head Office. Email from New York. Call from Zendesk Support. Invoice from Quickbooks Online.",
    "담당자 연락처를 적고 고객 만족도를 조사한다. 환자 성함은 비공개이다. 피보험자의 의사 소견서를 발급한다. 사감실입니다.",
    "직원 인증값을 확인하고 관리자 특정이 어렵다. 매수인 명의로 등기한다. 담당 조사역은 휴가다. 고객 재방문율이 높다.",
    "Order 66 was given. Case 2024 opened. File 12345 lines. Ticket 123,456 sold. Report by EOD, estimate TBD.",
    "정기전 이후. 고정기는 없다. 이정도면 된다. 유태인 역사. 고정용 나사. 안정기 도입. 조정기 고장",
    "Password: required. Password: ******** . Forgot password? The password is case sensitive. Security code is on the back. CVC is 3 digits.",
    "비밀번호는 8자리 이상으로 설정하세요. 비밀번호: 4자리 숫자. 암호: 영문+숫자. 暗証番号は4桁です。パスワードは8文字以上です。",
    "Пароль: не менее 8 символов. Owners: See schedule 2. Directors: Finance, Sales and HR",
    "Section 4 was born of a compromise. The patient was admitted on time. Japan had apologised.",
    "from 福岡 to 札幌 の便。千葉→東京。東京→大阪の移動です。能登半島と立川駅。シブヤシテン 普通口座の案内。",
    "현관문 2024년 교체, 공동현관 100호 앞, 대문 1234호.",
    "担当:営業部 / 担当:総務 / 主治医 確認中 / 受付:完了。平成30年の1234件、合計300の内。",
    "주문 010203 완료, 참조 0101234. 아저씨 말씀. 날씨가 좋다. 이 문서 는 접수자 : 없 음",
    "WHEREAS, Seller agrees. AGREED, Buyer shall pay. NOTE, Tenant pays. \"No,\" said Counsel. The employee number must be shown. AND/OR MS Word.",
    "The claim number is unknown. Staff ID cards are required. Meet at noon [at the office]. Part 01234 of 5. TERMS, Conditions and SECTION, Two.",
    "81, Solnae-ro, Gangnam-gu, Seoul\nContract terms follow. Card number 4539 1488 0343 6468",
    "담당자 본인의 연락처를 적는다. 직원 전원의 서명을 받는다. 고객 상담의 진술 내용. 로그인 정보: 없음. chrome으로 접속한다.",
    "방송이 끝났다. 소송이 진행된다. 운송이 지연된다. 이로운 점과 해로운 점. 금이든 은이든 상관없다. 한여름 변두리 풍경.",
    "금성은 행성이다. 위성은 돈다. 국민성은 다르다. 금지한 행위와 소지한 물건. 원하진 않는다. 방정식을 푼다.",
    "그리고 선생님, 확인했습니다. 초겨울 진달래와 미나리. 자유주의는 이념이다.",
    "The login page and username field. Order a VIN check. Telegram is a messenger. Line 12 and line: see below. The registration number must be shown.",
    "카드 결제와 생일 축하. カード会社のライン。Полис оформлен, карта выдана.",
    "Магазин сообщил о задержке. Господин ответил отказом. Верховный суд указал на ошибку. Россиянин подписал документ.",
    "Our partner Company will deliver. My husband and I agree. Their father May attend. His brother said so.",
    "記号 A と番号 5 を参照。조 과장된 표현과 유 대리점 계약.",
    "주문서(Purchase Order)와 임차료(Rent Amount), 원가율(Cost Ratio)을 적는다. 최종본(Final Version)은 별도이다.",
    "작업 명령서(Work Order)란 양 당사자가 합의한 문서이다. 유지비(Maintenance Fee)는 별도이다.",
    "이 과장된 표현은 삭제한다. 강 교수법을 배운다. 김 대리점은 문을 닫았다. 문 이사 계획은 없다. 수정이 필요하다. 지원이 있다.",
    "赤ちゃん用品とお子様くん、坊ちゃん。",
    "여성은 표정은 밝았다. 공지은 별도로 한다. 정해진 기간과 유효성을 확인한다. 조경수와 소유주, 방문수.",
    "札幌市中央区は人口が多い。横浜市の3地区で開催し、名古屋市は2回目である。株式会社の経営方針を定める。",
    "담당 상담원분께 문의하세요. 모든 환자분과 보호자분은 접수처로 오십시오.",
    "매도인과 매수인이 합의한다. 공사비와 자재비가 오른다. 안전성과 유효성을 평가한다. 이사회, 감사회, 주주회는 별도이다.",
    "Улица была пуста, дом закрыт. Версия 9.10 устарела.",
    "石川県と山口支店、千葉市の中村区役所、高橋工業は関東大会に参加した。森林と林業、原因と原則、宮崎大学。",
    "松本市で開催し、上野公園、東京都、永田町、神田駅前を回る。前田建設と吉田神社、内田洋行。",
    "이사회는 회사를 대표한다. 대표자는 법인을 대리하며, 회사는 제3자를 대리하지 않는다.",
    "성남시 분당구 관내 업체 12곳이 참여한다. 수원시 도로 3개 구간을 정비한다. 대전시 서구 앞으로 3년간 지원한다.",
    "진단명: 상세불명의 급성 위염\n우선순위: 높음\n제출기한: 다음 주\n지도교사 승인까지 필요합니다.",
    "본 위임장은 유효하다. 증인 소환장을 송달한다. 서류를 송부해 주시기 바랍니다. 사내 시스템 접근 권한.",
    "문의 사항은 고객센터로 연락하십시오. 해당 주민센터를 방문한다. CCTV 확인 절차가 필요하다. IPTV 설치.",
    "신청인 나머지 서류를 제출한다. 담당자 나중에 연락한다. 환자 수기로 작성한다. 고객 연수기 렌탈을 신청한다.",
    "고객님, 담당자님께 문의하세요. 선생님과 학부모님께 안내드립니다. 조합원님은 총회에 참석해 주세요.",
    "신청인 주소지를 확인한다. 환자 진료비는 별도이다. 고객 서비스를 개선한다. 별도의 변호사 비용은 없다.",
    "신청 결과: 접수\n처리 상태: 완료\n우선 순위: 높음",
    "제12조 2024년 개정. 표 3-1의 100가 1234개를 확인한다.",
    "구성원은 회의에 참석한다. 담당자는 연구원이며 책임자는 감리원이다. 신청인은 구성원이다.",
    "담당자는 감독관이다. 담당자는 부서장이며 책임자는 사무관이다. 대표는 사업주이다.",
    "보호자 부담금이 발생한다. 채무자 사용인이 서명한다. 대표 경영진이 참석한다.",
    "대표이사 선임은 이사회가 정한다. 빈도가 높다. 류머티즘 환자는 담당의 류마티스내과로 간다.",
    "顧問弁護士が確認する。社内担当弁護士に相談する。担当 営業部長",
    "경영진 이사 회의는 매월 개최한다. 신임 팀장은 인사부 과장과 협의한다. 담당 공무원이 확인한다.",
    "마케팅 팀장이 승인한다. 담당자는 전문가이며 책임자는 별도로 지정한다. 관리자는 정기적으로 점검한다.",
    "국회의원은 법률안을 제출할 수 있다. 배우자 공제는 별도로 신청한다.",
    "Effective Date는 서명일로 한다. Software License는 양도할 수 없다. Governing Law는 추후 협의한다.",
    "お客様への対応は丁寧に行うこと。神様 奥様 皆様 株式会社とは、株主が出資する会社をいう。",
    "氏名 住所 電話番号\n所属 部署 役職\n項目 金額 備考\n会議 資料 確認\n開始 時刻 終了 時刻",
    "売主と本契約書(以下「本書」という)、賃貸人と対象物件(以下「本物件」という)について定める。",
    "弁護 士が確認した。契約 書を提出する。",
    "Генеральный Директор утверждает график. Вера в успех и надежда на лучшее важны.",
    "ФИО Телефон Адрес Должность\nНаименование Количество Цена Сумма",
    "One hundred employees attended. Please keep your driver's license current and with you.",
]


@pytest.mark.parametrize("marked", FOUND)
def test_found(marked):
    text, wanted = "", []
    for i, piece in enumerate(LABEL.split(marked)):
        if i % 2:
            wanted.append((len(text), len(text) + len(piece)))
        text += piece
    covered = {i for s in ENGINE.detect(text) for i in range(s.start, s.end)}
    missed = [text[a:b] for a, b in wanted if any(text[i].isalnum() and i not in covered for i in range(a, b))]
    assert not missed


@pytest.mark.parametrize("text", CLEAR)
def test_ordinary_text_stays_clear(text):
    assert [(s.category.value, s.text) for s in ENGINE.detect(text)] == []


def test_a_phone_number_and_the_next_line_are_not_an_address():
    spans = ENGINE.detect("Call (415) 555-0142\nHenrike Vossberg\nSt. Brendan Clinic is closed on Mondays.")
    assert not [s.text for s in spans if s.category.value == "address"]


def test_hanja_in_a_korean_file_is_not_read_as_japanese():
    from redactor.detection.japanese import JapaneseDetector
    assert JapaneseDetector().detect("성명 金 吉童 및 株式會社") == []


@pytest.mark.parametrize("name", ["이미나", "강세나", "박해나", "이승한", "정요한", "조도한", "한동한", "권도한"])
@pytest.mark.parametrize("text", ["어제 {}{} 회사에 왔다.|이가", "{}{} 만났다.|을를", "{} 고객{} 문의했다.|이이", "{}의 주소{} 바뀌었다.|가가"])
def test_a_name_that_ends_like_a_verb_or_an_adverb(name, text):
    text, particles = text.split("|")
    closed = (ord(name[-1]) - 0xAC00) % 28 > 0
    assert any(name in s.text for s in ENGINE.detect(text.format(name, particles[0 if closed else 1])))


@pytest.mark.parametrize("text", [
    "계약을 변경한 고객이 있다. 이용한 고객님께 안내드립니다. 물건을 구매한 학생. 사고를 신고한 환자.",
    "이동한 거리와 조정한 값. 필요한 서류, 고요한 밤, 주요한 고객. 신기한 일.",
    "세미나가 열린다. 이미 나는 갔다. 강세나 약세를 보였다. 이번 시한을 넘겼다. 이 서한을 보낸다.",
    "단말 공유나 기타 유사 행위. 신체적 상해나 부수적 손해. 보증의 배제나 책임의 제한. 통지나 책임 없이. 법률을 준수할 책임.",
])
def test_verbs_and_nouns_that_look_like_names(text):
    assert [s.text for s in ENGINE.detect(text) if s.category.value == "person"] == []
