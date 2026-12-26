"""An unread name in a table on a scan gets a box because its column is headed "name"."""

import numpy as np
import pytest

from redactor.ocr.name_cells import _HEADING, unread_name_cells

HEADING = ("氏名", (30.0, 20.0, 60.0, 34.0), 0, 0.95)
READ = ("鷹取", (30.0, 100.0, 60.0, 114.0), 2, 0.95)


def table(*inked, ruled=True):
    """A two-column table with rows at 10, 50, 90 and 130 and blobs of ink."""
    gray = np.full((900, 700), 255, np.uint8)
    if ruled:
        for y in (10, 50, 90, 130):
            gray[y:y + 2, 20:602] = 0
        for x in (20, 300, 600):
            gray[10:132, x:x + 2] = 0
    for x0, y0, x1, y1 in ((30, 20, 60, 34), *inked):
        for x in range(x0, x1, 6):
            gray[y0:y1, x:x + 3] = 0
    return gray


def test_an_unread_cell_under_the_heading_is_boxed():
    found = unread_name_cells(table((30, 60, 90, 74), (30, 100, 60, 114)), 1.0, [HEADING, READ], [])
    assert len(found) == 1
    x0, y0, x1, y1 = found[0]
    assert x0 <= 30 and y0 <= 60 and x1 >= 87 and y1 >= 74 and y1 < 90


def test_a_half_read_name_is_boxed_whole():
    half = ("東", (30.0, 60.0, 50.0, 74.0), 1, 0.93)
    (box,) = unread_name_cells(table((30, 60, 90, 74)), 1.0, [HEADING, half], [])
    assert box[0] <= 30 and box[2] >= 87


@pytest.mark.parametrize("case", ["read", "covered", "empty", "other column", "no table", "no heading"])
def test_nothing_is_boxed_without_need(case):
    ink = {"empty": [], "other column": [(320, 60, 380, 74)]}.get(case, [(30, 60, 90, 74)])
    words = [HEADING, *([("東雲蒼介", (30.0, 60.0, 90.0, 74.0), 1, 0.95)] if case == "read" else [])]
    if case == "no heading":
        words = [("品目", *HEADING[1:])]
    covered = [(28.0, 58.0, 92.0, 76.0)] if case == "covered" else []
    assert unread_name_cells(table(*ink, ruled=case != "no table"), 1.0, words, covered) == []


def test_headings():
    for text in ("氏名", "お名前", "성명", "Name성명", "Name", "ФИО", "姓名："):
        assert _HEADING.fullmatch(text)
    for text in ("Company Name", "품명", "file", "会社名"):
        assert not _HEADING.fullmatch(text)
