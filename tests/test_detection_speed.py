"""Odd input (long blank runs, a page of labels, endless hyphens) must not stall detection."""
import time

import pytest

from redactor.detection.casual_addresses import CasualAddressDetector
from redactor.detection.english_records import EnglishRecordDetector
from redactor.detection.contacts import ContactDetector
from redactor.detection.european import EuropeanDetector
from redactor.detection.japanese import JapaneseDetector
from redactor.detection.labelled_values import LabelledValueDetector
from redactor.detection.mixed_names import MixedNameDetector
from redactor.detection.name_columns import NameColumnDetector
from redactor.detection.name_lists import NameListDetector
from redactor.detection.latin_names import LatinNameDetector
from redactor.detection.birthdays import BirthdayDetector
from redactor.detection.case_papers import CasePaperDetector
from redactor.detection.exported_data import ExportedDataDetector
from redactor.detection.formal_papers import FormalPaperDetector
from redactor.detection.lone_first_names import LoneFirstNameDetector
from redactor.detection.quick_notes import QuickNoteDetector
from redactor.detection.daily_papers import DailyPaperDetector
from redactor.detection.relatives import RelativeDetector
from redactor.detection.org_names import OrgNameDetector

N = 60_000
ODD = {
    "spaces": "Name " + " " * N, "capitals": "Name " + "Aa Bb " * (N // 6), "labels": "성명\n" * (N // 3), "label and name": "Name\nAa Bb\n" * (N // 11),
    "hyphens": "Aa-Bb-" * (N // 6), "hangul": "성명 " + "가나 " * (N // 3), "kanji": "小田中" * (N // 3), "kana": "アイウ" * (N // 3),
    "blank lines": "참석자\n" + "\n" * N, "digits": "1234567" * (N // 7), "days": "Monday Tuesday Wednesday Aabbq " * (N // 30),
}


@pytest.mark.parametrize("detector", [NameColumnDetector(), NameListDetector(), LabelledValueDetector(), EnglishRecordDetector(), JapaneseDetector(), MixedNameDetector(), CasualAddressDetector(), OrgNameDetector(), EuropeanDetector(), LatinNameDetector(), ContactDetector(), RelativeDetector(), BirthdayDetector(), DailyPaperDetector(), CasePaperDetector(), QuickNoteDetector(), ExportedDataDetector(), FormalPaperDetector(), LoneFirstNameDetector()], ids=lambda d: d.name)
@pytest.mark.parametrize("kind", ODD)
def test_odd_input_is_read_quickly(detector, kind):
    began = time.process_time()
    detector.detect(ODD[kind])
    assert time.process_time() - began < 4
