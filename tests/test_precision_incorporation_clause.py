from redactor.detection.engine import HybridDetector
from redactor.detection.korean import KoreanDetector
from redactor.models import Category


def test_incorporation_clause_does_not_steal_the_company_prefix():
    text = '대한민국법에 따라 설립된 주식회사 한빛솔루션이 계약한다. 설립된 날짜를 기재한다.'
    spans = HybridDetector([KoreanDetector()]).detect(text)
    orgs = [s.text for s in spans if s.category is Category.ORG]
    assert '주식회사 한빛솔루션' in orgs
    assert not any('설립된' in name for name in orgs)


def test_unusual_company_name_is_retained_without_an_incorporation_clause():
    text = '설립된 주식회사와 한빛 주식회사가 계약한다.'
    spans = HybridDetector([KoreanDetector()]).detect(text)
    assert any(s.text == '설립된 주식회사' and s.category is Category.ORG for s in spans)
    assert any(s.text == '한빛 주식회사' and s.category is Category.ORG for s in spans)
