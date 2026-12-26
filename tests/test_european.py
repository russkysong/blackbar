"""Letters in German, French, Spanish, Italian, Portuguese, Dutch and Vietnamese."""
import pytest

from redactor.detection.engine import build_engine
from redactor.detection.european import EuropeanDetector

ENGINE = build_engine("deterministic")


@pytest.mark.parametrize("text, values", [
    ("Sehr geehrte Frau Annegret Köhler,\nIhr Termin bei Dr. Ulrich Baumgärtner ist am 4. März. Anschrift: Lindenstraße 14, 50674 Köln. Tel. 0221 4711893. IBAN DE89 3704 0044 0532 0130 00. geboren am 12.05.1979",
     ["Annegret Köhler", "Ulrich Baumgärtner", "Lindenstraße 14, 50674 Köln", "0221 4711893", "DE89 3704 0044 0532 0130 00", "12.05.1979"]),
    ("Chère Madame Solène Desrochers,\nVotre rendez-vous avec le Dr Thibault Marchand. Adresse : 18 rue des Lilas, 69003 Lyon. Tél. 04 78 12 45 90. Né le 7 juin 1982. N° sécu 2 82 06 69 123 456 78",
     ["Solène Desrochers", "Thibault Marchand", "18 rue des Lilas, 69003 Lyon", "04 78 12 45 90", "7 juin 1982", "2 82 06 69 123 456 78"]),
    ("Estimada Sra. Itziar Mendizábal:\nSu cita con el Dr. Gonzalo Arrieta. Dirección: Calle Mayor 23, 28013 Madrid. Tel. 612 345 678. DNI 12345678Z. Nacido el 3 de abril de 1975",
     ["Itziar Mendizábal", "Gonzalo Arrieta", "Calle Mayor 23, 28013 Madrid", "612 345 678", "12345678Z", "3 de abril de 1975"]),
    ("Gentile Signora Ludovica Ferraris,\nil dott. Ettore Bassani la aspetta. Indirizzo: Via Garibaldi 7, 20121 Milano. Tel. 02 8645 1290. Codice fiscale FRRLVC80A41F205X. Nata il 1 gennaio 1980",
     ["Ludovica Ferraris", "Ettore Bassani", "Via Garibaldi 7, 20121 Milano", "02 8645 1290", "FRRLVC80A41F205X", "1 gennaio 1980"]),
    ("Prezada Senhora Iracema Quintela,\nMorada: Rua das Flores 112, 1200-195 Lisboa. Telemóvel 912 345 678. CPF 123.456.789-09. Nascida em 14 de maio de 1969",
     ["Iracema Quintela", "Rua das Flores 112, 1200-195 Lisboa", "912 345 678", "123.456.789-09", "14 de maio de 1969"]),
    ("Geachte mevrouw Marijke van der Velden,\nMevrouw Marijke van der Velden, Prinsengracht 263, 1016 GV Amsterdam. Telefoon 020 556 7105. Geboortedatum: 12-06-1971",
     ["Marijke van der Velden", "Prinsengracht 263, 1016 GV Amsterdam", "020 556 7105", "12-06-1971"]),
    ("Kính gửi chị Nguyễn Thị Hồng Nhung,\nĐịa chỉ: 25 Lê Lợi, Quận 1, TP. Hồ Chí Minh. ĐT: 0903 456 789. CCCD 079185001234",
     ["Nguyễn Thị Hồng Nhung", "25 Lê Lợi, Quận 1, TP. Hồ Chí Minh", "0903 456 789", "079185001234"]),
])
def test_the_details_of_a_letter_are_marked(text, values):
    covered = {i for s in ENGINE.detect(text) for i in range(s.start, s.end)}
    assert [v for v in values if any(c.isalnum() and text.index(v) + i not in covered for i, c in enumerate(v))] == []


@pytest.mark.parametrize("text", [
    "Spring 2024 and String 10. Boxing Ring 3. Via Section 5 and Via Appendix 3. Plaza 5 opens. Order 1234567 A and part 12345678.",
    "Der Vertrag beginnt am 4. März 2024. Frau Präsidentin, sehr geehrte Damen und Herren! Der Weg 3 ist gesperrt.",
    "Le contrat commence le 7 juin 2024. Madame la Présidente, Mesdames et Messieurs. Le cours 5 est annulé.",
    "El contrato empieza el 3 de abril de 2024. Señor Director: adjunto el informe. La reunión es a las 10.",
    "Hợp đồng bắt đầu từ ngày 5 tháng 3. Công ty chịu trách nhiệm về chất lượng sản phẩm. Điều 12 khoản 3.",
])
def test_ordinary_sentences_stay_clear(text):
    assert [s.text for s in EuropeanDetector().detect(text)] == []
