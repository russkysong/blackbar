"""A known first name beside a surname anywhere in a sentence: "Priya Raghunathan's file", "(Mei-Ling Zhao)", "Seán Ó Briain/HR"."""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

from redactor.models import Category, Source, TextSpan

_MORE = (
    # Britain and Ireland, West and southern Africa
    "percy alfie finley reuben louie jude geraint cerys olwen noreen doreen maude ethel gladys gertrude beryl hilda enid nellie denise debbie tracey hayley leanne stacey evie matilda jemima demelza geoff hubert tarquin crispin "
    "leroy marlon akua folasade olumide lindiwe khadija amina simran akiko jovana mathilde freja glenda moira mhairi wayne allan "
    # Arabic, Persian, Turkish, South Asian
    "muhammad mohamed mohammad mohamad ahmad amir ameer leila layla maryam mariam noor nour samira rania tariq karim kareem jamal malik imran bilal hamza hussein hussain hasan mustafa mahmoud mahmud khaled walid waleed ziad "
    "nabil samir farid faisal fahad saad salman sultan yasin yasmin yasmine jasmin zahra zara hana huda salma aaliyah nadia nadine dina rima reem lina abdul abdullah abdulrahman othman osman idris ismail yousef yousuf rashid rashida hakim "
    "reza ali-reza mehdi mehmet murat emre burak ahmet fatma elif zeynep ayse aylin deniz selin cem kemal orhan hakan serkan tolga volkan arash babak behnam cyrus dariush farhad kaveh nasrin parisa shirin soraya "
    "ravi rahul sanjay deepak neha anjali sunita asha manish mahesh ramesh suresh naveen praveen pradeep prakash rajesh rakesh sachin sandeep vikas vikram vinod vivek ashok arvind anand ajay abhishek akash ankit ankur aarav "
    "gaurav gautam girish harish hitesh jatin karthik kiran krishna kunal lalit madhav manoj mohan mukesh nikhil nitin pankaj pranav ritesh satish shankar shyam siddharth srinivas subhash tushar varun venkat yash "
    "aarti aishwarya archana bhavna chitra deepa deepika geeta gita gayatri jaya jyoti kajal kalpana komal lata madhuri mamta manisha megha nandini nikita padma pallavi preeti priyanka radha radhika rashmi rekha renu ritu roshni "
    "sangeeta sarita seema shalini shanti shilpa shobha shweta smita sneha sonali sudha sushma swati tanvi uma usha vandana vidya gurpreet harpreet jaspreet manpreet amrit navjot sukhdeep farhan faraz asif aslam ayesha "
    "bushra fariha nasreen nazia parveen rehana rubina saima shabana shazia sadia tahira zainab zubair usman umar waqas junaid kashif naveed nadeem saeed shahid tahir wasim zahid "
    # German, Dutch, Nordic
    "solveig henrik nils karin birgit helga gunter günther gunther heinz uwe matthias andreas katrin anke silke jürgen jörg björn sören søren jens jochen joachim johann johannes hans horst helmut gerhard gerd ernst erwin egon dietmar detlef "
    "bernd burkhard eckhard ekkehard friedrich fritz georg gisela gudrun hannelore heike heiko heidrun hildegard ilse inge irmgard jutta kerstin lothar manfred marlies monika norbert otto petra rainer reinhard renate roland rolf rudolf "
    "sabine siegfried sigrid steffen steffi stefanie susanne tobias torsten thorsten traudl ulla ulrich ulrike ursula ute verena volker waltraud werner wilhelm wolfgang annegret anneliese annika antje bettina brunhilde christa claudia cornelia "
    "dagmar doris edeltraud elke florian franziska maximilian moritz lukas leonie jannik niklas marijke annemieke anouk bram daan femke floor gerrit hendrik ingeborg jeroen joost joris jurgen karel katrien klaas koen lieke lotte maarten margriet mieke "
    "pieter roos ruud sanne sjoerd thijs tijmen wouter willem willemijn yvonne aksel arne asbjørn asbjorn bent birgitte bjarne eirik einar elin espen frode gunnar haakon hakon halvor harald hilde håkon ingrid ingvild jorunn jørgen kari kjell knut "
    "lars-erik leif liv marit mette mikkel morten odd olav oddvar per-erik ragnhild randi rasmus rune sigurd siri sissel stein steinar stian svein tone tor torbjørn tore torill tove trond trygve vidar aino eero eeva heikki ilkka jari juha jukka "
    "kaisa kalle kimmo lauri leena marja markku matti mika mikko minna outi paavo pekka pentti pirjo päivi riitta satu seppo tapio timo tuomas tuula veikko ville agneta anna-lena birgitta gunilla göran håkan kerstin lennart lisbeth ulf ulrika åke åsa "
    # French, Italian, Spanish, Portuguese, Romanian
    "françois francois philippe thierry benoit benoît olivier laurent céline celine sylvie nathalie brigitte véronique veronique frédéric frederic frédérique aurélie aurelie aurélien bastien baptiste bénédicte capucine cécile cecile chantal christophe "
    "clémence clement clément colette corinne cyril delphine didier dominique edouard édouard éliane élise elodie élodie émilie emmanuelle étienne etienne eugénie fabien fabrice florent gaëlle gaël geneviève genevieve georges ghislaine gilles gérard "
    "guillaume gwenaëlle hélène helene henri hervé hugues isabelle jean-luc jean-paul jean-pierre jean-marc jean-claude jean-françois jérôme jerome joël josiane jocelyne julien laetitia lætitia laurence loïc loic ludovic lucie lucien madeleine "
    "magali marcel marie-claire marine mathieu maxime mireille monique muriel nicolas noémie odile pascal pascale patrice quentin raphaël régine régis rémi rémy romain sébastien sebastien séverine solène stéphane stephane stéphanie sylvain thibault "
    "thibaut valérie virginie xavier yann yannick yves yvette zoé amélie anaïs "
    "giovanni giuseppe luca matteo alessandro giulia chiara paolo alberto alessandra alessia andrea-maria angelo antonella antonio arianna beatrice bruno carlo caterina claudio cristiano cristina daniele dario davide domenico elena-maria eleonora elisabetta "
    "emanuele enrico enzo ettore eugenio fabio fabrizio federica federico filippo flavia flavio franca franco gabriella gennaro giacomo gianluca gianni giorgia giorgio giovanna ilaria ivana lorenzo luciana luciano ludovica luigi luisa manuela marcello "
    "margherita mariangela marina mario martina massimo maurizio mauro michela michele mirko monica nicola ornella ottavia paola patrizia piero pietro raffaele raffaella renato riccardo roberta roberto rocco rosanna salvatore sandro sergio silvana "
    "silvia simona simone stefania stefano teresa tiziana umberto valentina valeria valerio vincenzo vito vittoria "
    "fernando pablo pilar adriana agustín agustin alba alberto alfonso alfredo alonso álvaro alvaro amparo ángel ángeles antonia arturo asunción aurora-maria beatriz belén belen begoña bernardo blanca borja candela carlota carolina-maria catalina concepción "
    "consuelo cristóbal cristobal dolores eduardo elvira emilio encarnación enrique ernesto esperanza estefanía esteban eugenia eusebio federico felipe félix fermín francisca francisco gabriela gerardo germán gonzalo graciela gregorio guadalupe guillermo gustavo héctor "
    "hector hernán hugo humberto ignacio íñigo inés ines inmaculada irene-maria isidro itziar jacinto jaime jerónimo jesús joaquín joaquin jorge josé josefa josefina jordi laia leandro leticia lourdes-maria lorena luciana macarena magdalena manolo "
    "marcela marcelo marcos margarita mariana mariano maricarmen marisol marta martín mateo matías maite mercedes-maria mireia montserrat nieves norberto nuria núria octavio olga óscar oscar paloma patricio paula purificación rafael ramiro ramón ramon raquel raúl raul "
    "rebeca ricardo rocío rocio rodolfo rodrigo rogelio rosario rubén ruben salvador santos sebastián soledad susana tomás tomas trinidad vicente victor-manuel vicenta ximena yolanda zulema "
    "joão joao tiago paulo afonso anabela armando augusto caetano célia conceição cláudia deolinda diogo duarte edson fátima filipa filipe flávia gilberto gonçalo graça guilherme heitor helena-maria henrique iracema isaura ivone jandira josué juliana leonor lúcia "
    "luís luis-felipe luzia manuel mafalda márcia márcio marília maurício mônica natália neide nélson otávio patrícia raimundo renata rosângela rui sandra-maria sérgio simão teodoro thiago vânia vasco vera-lúcia vinícius wagner "
    "adrian-ion bogdan ciprian constantin corneliu cosmin costin dănuț doina dragoș dumitru florentina florin gheorghe horia ileana ioana ion ionuț irina liviu lucian luminița marian marius mihai mihaela mircea nicolae octavian ovidiu radu răzvan "
    "rodica sorin ștefan tudor vasile viorel vlad "
    # Irish, Welsh, Scots
    "niamh aoife ciara siobhan siobhán sinead sinéad roisin róisín eoin cillian padraig pádraig seán seamus séamus aine áine aisling ailbhe bríd brid caoimhe ciaran ciarán clodagh colm conall conor cormac cathal dara darragh deirdre dervla diarmuid "
    "donal donncha eamon eamonn éamon eilis eilish eimear emer eoghan fergal fergus fiona fionn finbar fintan gearoid grainne gráinne lorcan maeve mairead máiréad malachy muireann nuala oisin oisín oonagh orla orlaith peadar rory ronan ruairi saoirse sorcha tadhg "
    "una úna aled aneurin angharad bethan branwen bronwen bryn carys catrin ceri dafydd delyth dewi dilwyn dylan eirlys eleri emlyn emrys ffion gareth gethin glenys glyn gwen gwenllian gwilym gwyneth huw hywel idris ieuan ifan iolo iestyn iwan llinos llew "
    "lowri mair megan meirion menna mererid myfanwy nerys nia non owain rhian rhiannon rhodri rhys sian siân sioned tegan tomos alasdair alistair alastair ailsa aonghas callum catriona eilidh ewan euan fergus finlay gillian gregor hamish iain isla "
    "kirsty lachlan mairi malcolm morag murdo rhona ruaridh shona struan "
    # Slavic, Baltic, Greek, Hungarian
    "olga dmitri dmitry dmitriy vladimir sergei sergey svetlana yuri yury katarzyna agnieszka piotr pawel paweł tomasz krzysztof zofia aleksander aleksandr aleksandra alexei alexey alexandre anastasia anatoly andrei andrey andrzej anya arkady artem "
    "boris bogna bogusław bohdan bożena czesław danuta dariusz denis dorota elżbieta ewa evgeny evgeni evgenia fyodor gennady grzegorz halina hanna henryk igor ilya irena iwona jacek jadwiga jakub janusz jaroslav jarosław jerzy jiri jiří joanna "
    "józef justyna kamil karolina kasia kazimierz kirill konstantin ksenia larisa leonid leszek ludmila lyudmila łukasz lukasz maciej magda małgorzata malgorzata marek mariusz mateusz mikhail mieczysław milan milena miroslav mirosław nadezhda natalia nikita-ivan "
    "nikolai nikolay oksana oleg oleksandr oleksii ondřej pavel przemysław radoslav radosław roksana ruslan ryszard sławomir stanislav stanisław stanislaw stepan szymon taras tatiana tatyana tetiana vadim valentin valeriy vasily vasyl václav vera-ivanova viktor "
    "viktoria vitaly vitalii volodymyr vyacheslav wiesław witold wojciech yaroslav yekaterina yelena yevgeny zbigniew zdeněk zdenek zoya zuzana dragan dušan dusan goran ivica jelena jovan marko milica miloš milos mirjana nenad nikola petar slobodan snežana "
    "srdjan tihomir vesna vuk zoran zlatko andris arvydas gintaras janis jānis jonas-petras juris kęstutis mindaugas rasa vytautas aggelos alexandros anastasios athanasios christos despina dimitra dimitris dimitrios eleni evangelos georgios giannis ioannis "
    "katerina konstantinos kostas kyriakos maria-eleni nikos nikolaos panagiotis spyros stavros theodoros vasiliki vassilis yannis attila balázs béla csaba eszter ferenc gábor gyula györgy ilona imre istván jános katalin lászló miklós sándor tamás tibor zoltán zsolt zsuzsanna "
    # African
    "chidi adaeze nkechi tunde segun adebayo adeola ademola aduke afolabi akin akinyi amara aminata amadou babatunde bukola chiamaka chidinma chika chinedu chinonso chinwe chukwuemeka dayo ebere ebuka efua ekene emeka femi folake funmi funke ifeanyi "
    "ifeoma ikechukwu jelani kelechi kehinde kwabena kwaku kwesi lekan makena mamadou moussa naledi nana nneka nnamdi nomsa ngozi obinna ola olamide olufemi oluwaseun oluwatobi onyeka ousmane rotimi sade sekou simisola siphesiwe sipho taiwo temitope "
    "tendai thabo thandiwe themba tobi tolu uche uchenna wanjiru wambui wangari yemi yewande zanele zodwa "
    # East and Southeast Asian
    "mei mei-ling mei-lin xiu xiuying takashi haruka linh thanh minh nguyễn trang thuy hoang huong phuong quang tuan dung hung duc hiroko hideo hideki hiroki hisashi hitoshi isamu itsuki junichi junko kaori kaoru katsumi kazuki kazuko kazuo keiko keisuke kenichi "
    "kenta kiyoshi koichi koji kumiko kyoko makoto mamoru manabu mariko masako masami masao masaru masashi mayumi megumi michiko midori minoru mitsuko miyuki naoki naoko naomi-san nobuko noboru nobuo noriko osamu reiko rika ryosuke ryota satoko "
    "satoru satoshi sayuri shigeru shinichi shinji shiori shota shun sota susumu tadashi taichi takahiro takako takayuki takeshi takuya tatsuya tetsuo tetsuya tomoko tomomi toshiko toshio tsutomu yasuko yasuo yoichi yoko yoshiko yoshio yuichi yuka yukari yukiko yumi yumiko yusuke yutaka "
    "xiaoming xiaoli xiaoyan jianguo jianhua zhiwei weiming guoqiang haiyan lihua meiling yuching chia-hao chun-hua hsiao-ling shu-fen wen-hsiung pei-shan yi-ting somchai somsak siriporn supachai malee nattapong kanya ratana budi agus bambang dewi dwi eko endang "
    "hendra indah joko made ketut putu ratna siti slamet sri wahyu wayan yanti nur aisyah azlan farah hafiz faizal norazlina rosmah zulkifli "
    # English forms outside the short list
    "imogen tamsin saskia delphine-anne rosalind rosamund philippa pippa ottilie araminta cressida cordelia ophelia octavia persephone peregrine piers lysander leopold ignatius horatio hester hermione gwendolyn guinevere evander esmeralda ezekiel ezra "
    "ebenezer desmond demetrius deandre dashawn darnell cedric cassius caspian bartholomew barnaby augustine auberon atticus ambrose alaric tyrone tyrese trevon terrell shaniqua shanice shaquille latoya lakisha keisha kiara jermaine jamar demarcus antwan "
    "tabitha thaddeus theodora thelma ursula-anne winifred wilhelmina zachariah zebediah").split()
_AMBIGUOUS = frozenset(
    "hana uma lina sri made malee dung hung rasa non una nana odd tone satu cem dara jaya dewi ola tobi ion amara floor stein santos mercedes trinidad rosario dolores consuelo soledad esperanza nieves aurora "
    "alma major minor asha lata milan vita gita deniz sultan malik orion tudor wagner prince sade shun angel felix leo max art kiran krishna shanti atticus".split())
_NOT_A_SURNAME = (
    r"(?!(?:Hospital|School|Street|Boulevard|Parkway|Terrace|Crescent|Gardens|Grove|Heights|Valley|County|City|Bridge|River|Lake|Mountain|Way|Road|Avenue|Lane|Drive|Court|Close|Square|Place|Park|House|Hall|Award|Prize|Act|Bakery|Church|Cathedral|University|College|Institute|Foundation|Trust|Day|Bay|Beach|Island|Airport|Station|Hotel|"
    r"Medical|Clinic|Center|Centre|Museum|Theatre|Theater|Gallery|Library|Press|Records|Group|Inc|Ltd|LLC|Corp|Company|Co|Bank|Airlines|Motors|Services|Solutions|Systems|Method|Model|Theorem|Test|Scale|Syndrome|Disease|Index|Law|Effect|"
    r"The|And|Or|But|For|From|With|To|In|On|At|By|Is|Was|Will|Has|Had|Can|May|If|When|As|Of|A|An|I|He|She|They|We|You|It|This|That|These|Those|Please|Yes|No|Not|Also|Then|"
    r"Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday|January|February|March|April|June|July|August|September|October|November|December|"
    r"Phone|Tel|Email|Address|Name|Date|Signature|Patient|Client|Manager|Director|Officer|President|Secretary|Department|Team|Report|Version|License|Licence|Api|Server|Font|Sans|Serif|Mono|Regular|Bold|Italic)(?![a-zß-ÿ]))")
_UP = "A-ZÀ-ÖØ-ÞĀĂĄĆČĎĐĒĘĚĞĢĪĮİĶŁŃŅŇŐŒŘŚŞŠŢŤŪŮŰŹŻŽȘȚ"
_LOW = "a-zß-öø-ÿāăąćčďđēęěğģīįıķłńņňőœřśşšţťūůűźżžșț"
_WORD = rf"[{_UP}][{_LOW}]+(?:-[{_UP}]?[{_LOW}]+)?"
_SURNAME = rf"(?:(?:van|von|der|den|de|la|le|del|della|di|da|dos|das|do|du|bin|bint|ibn|al|el|ten|ter|zu|ap|ab)[ ]|(?:al|el)-|Al-|El-|Ó[ ]|Ní[ ]|Nic[ ]|Mac[ ]|[OD]['’])*{_NOT_A_SURNAME}(?:Ma?c)?{_WORD}"
_NAME = re.compile(rf"(?<![\w./#&$-])(_?)({_WORD})((?:[ ][{_UP}]\.?|[ ]{_WORD})?[ ]{_SURNAME})(?![{_LOW}{_UP}\d@])(?![ ](?:Street|Road|Avenue|Lane|Drive|Boulevard|Court|Close|Square|Place|Way|Terrace|Crescent|Hospital|School|University|College|Institute|Foundation|Trust|Airport|Park|Bridge|Award|Prize)(?![a-z]))")


def _plain(name: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", name.lower()) if not unicodedata.combining(c))


@lru_cache(maxsize=1)
def _known() -> frozenset[str]:
    from redactor.detection.first_names import _ALSO_SOMETHING_ELSE
    from redactor.detection.patterns import _CONTEXT_GIVEN_NAMES, _GIVEN_NAMES

    return frozenset(map(_plain, set(_GIVEN_NAMES) | set(_MORE))) - _ALSO_SOMETHING_ELSE - _CONTEXT_GIVEN_NAMES - _AMBIGUOUS


def starts_with_a_first_name(words: list[str]) -> bool:
    """"the Siobhan Kearney case" is about a person, "the Change Order" is not."""
    first = _plain(words[0])
    return len(words) >= 2 and (first in _known() or first.split("-")[0] in _known())


class LatinNameDetector:
    name = "latin_names"

    def detect(self, text: str) -> list[TextSpan]:
        from redactor.detection.patterns import _NAME_STOPWORDS, _ORG_SUFFIX_WORDS

        out: list[TextSpan] = []
        at = 0
        while m := _NAME.search(text, at):
            # "Friday Priya Raghunathan": the next word may be the first name.
            at = m.end(2)
            first = _plain(m.group(2))
            if first not in _known() and first.split("-")[0] not in _known():
                continue
            rest = {w.lower().strip(".") for w in m.group(3).split()}
            if rest & (_NAME_STOPWORDS | _ORG_SUFFIX_WORDS):
                continue
            at = m.end()
            out.append(TextSpan(start=m.start(2), end=m.end(), text=text[m.start(2):m.end()], category=Category.PERSON, confidence=0.86, sources=[Source.STRUCTURE], subtype="name_list"))
        return out
