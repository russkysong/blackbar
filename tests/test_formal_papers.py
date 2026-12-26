"""Words around titles, tickets and relatives that name no one."""
import pytest

from redactor.detection.engine import build_engine
from redactor.detection.formal_papers import FormalPaperDetector


@pytest.mark.parametrize("text", [
    "Mother of Pearl inlay",
    "Father of the Nation",
    "Sister of Mercy",
    "Son of God",
    "wife of Bath",
    "follow @types/node",
    "import @angular/core",
    "@param name the name",
    "add @media print",
    "Ticket: 404",
    "PAX 12 LHR 07FEB24",
    "Lab: closed",
    "Specimen: blank",
    "sample: 2024",
    "Discord: join our server",
    "twitter: coming soon",
    "총무과장 회의",
    "팀장 보고",
    "담당과장 전결",
    "지점장 공석",
    "부장 이하 직원",
    "안수 집사",
    "명예 권사",
    "청년 성도",
    "소대장 임명",
    "대위 진급",
    "접수번호 확인",
    "문서번호 표기",
    "총무과장 승인",
    "국장 주재 회의",
    "이장 선거",
    "간사 회의",
    "형제 자매",
    "우리 목사님",
    "지난 주일",
    "중사 계급",
    "故障の原因",
    "故意の過失",
    "亡命者",
    "故郷の山",
    "| Total A | F | x |",
    "driver Safety Course",
    "patient Information Leaflet",
    "witness Statement Form",
    "tenant Services Portal",
    "my son, The best",
    "her mother, Monday",
    "our sister, London",
    "mum Friday",
    "dad May",
    "Vitamin C (tablets)",
    "Plan B (see below)",
    "Hepatitis B - vaccine",
    "your reference",
    "our ref: none",
    "claim ref 24",
    "배우자 공제를",
    "남편 이해가",
    "장남 우선은",
    "父・母が",
    "兄・弟の",
    "夫・妻は",
    "祖父・祖母から",
    "母・子の",
    "050-12",
    "현관 번호",
    "The patient Experience Team"
])
def test_titles_and_labels_alone_name_no_one(text):
    assert [s.text for s in FormalPaperDetector().detect(text)] == []


@pytest.mark.parametrize("text, detail", [
    ("Договор подписан Ткачом Мироном Ильичом вчера.", "Ткачом Мироном Ильичом"),
    ("証人 東雲\n澄江 が署名", "東雲\n澄江"),
    ("insurer\nref 88213/PV. Injury", "88213/PV"),
    ("claim ref\nHMX-4482/19 attached", "HMX-4482/19"),
])
def test_details_at_the_end_of_a_line(text, detail):
    start = text.index(detail)
    covered = {i for s in build_engine("deterministic").detect(text) for i in range(s.start, s.end)}
    assert [c for i, c in enumerate(detail, start) if c.isalnum() and i not in covered] == []
