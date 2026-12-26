"""The same name in every Russian case, before Japanese particles, and beside English punctuation."""
import pytest

from redactor.detection.engine import build_engine

ENGINE = build_engine("deterministic")


def covered(text, name):
    marked = {i for s in ENGINE.detect(text) for i in range(s.start, s.end)}
    at = text.index(name)
    return all(at + i in marked for i, c in enumerate(name) if c.isalpha())


@pytest.mark.parametrize("name", [
    "Сергей Кравцов", "Сергея Кравцова", "Сергею Кравцову", "Сергеем Кравцовым", "Сергее Кравцове", "Марины Гордеевой", "Марину Гордееву",
    "Ильёй Чайковским", "Ольгой Бондаренко", "Петру Мельнику", "Анной Ткач", "Тимуром Хасановым", "Алии Сафиной", "Алиёй Сафиной"])
def test_russian_cases(name):
    for frame in ("Вчера видели {}.", "Договор подписан {} и директором.", "Разговор шёл о {} и сроках.", "Без {} не начинать."):
        assert covered(frame.format(name), name), frame


@pytest.mark.parametrize("name", ["佐藤健一", "渡辺美咲", "小林優奈"])
def test_japanese_particles(name):
    after = "は が を に の と も へ から まで や には とは について による によると において 様 さん 氏 君 先生 宛 宛て 本人 夫妻 一家 側 ら 名義".split()
    assert [p for p in after if not covered(f"昨日、{name}{p}連絡した。", name)] == []


@pytest.mark.parametrize("name", ["Siobhan Kearney", "Priya Raghunathan", "Mei-Ling Zhao", "Seán Ó Briain", "Jean-Luc Moreau", "Aisha bint Khalid"])
def test_english_punctuation(name):
    frames = ["{}'s file", "{}’s file", "with {}, who", "({})", '"{}"', "{}/HR", "{}:", "{};", "{} (62)", "*{}*", "_{}_", "{}--", "{}, 42,", "{} & family", "{}?", "the {} case"]
    assert [f for f in frames if not covered("We spoke about it on Friday " + f.format(name) + " and then it was closed.", name)] == []


@pytest.mark.parametrize("text", [
    "松本から電車に乗る。上田から長野へ移動。清水が湧く。上野へ行く。和田は岬。橋本と柏木は駅名です。",
    "Без Гарантии Продавца. От Имени Общества. Согласно Договору Поставки.",
])
def test_places_and_words_stay_clear(text):
    assert [s.text for s in ENGINE.detect(text) if s.category.value == "person"] == []


def test_a_street_named_after_a_person_is_not_the_person():
    from redactor.detection.latin_names import LatinNameDetector

    assert LatinNameDetector().detect("2811 Ponce de Leon Boulevard. Martin Luther Street is closed, Victoria Station and Henrik Ibsen School too.") == []
