"""Optional Microsoft Presidio adapter for local Deep Scan."""

from __future__ import annotations

from redactor.detection.dates import classify_date
from redactor.detection.patterns import _trim
from redactor.models import Category, Source, TextSpan

_ENTITY_MAP = {
    "PERSON": Category.PERSON,
    "ORGANIZATION": Category.ORG,
    "LOCATION": Category.ADDRESS,
    "EMAIL_ADDRESS": Category.EMAIL,
    "PHONE_NUMBER": Category.PHONE,
    "DATE_TIME": Category.DATE,
    "US_SSN": Category.SSN,
    "CREDIT_CARD": Category.CREDIT_CARD,
    "IBAN_CODE": Category.BANK,
    "US_BANK_NUMBER": Category.BANK,
    "US_DRIVER_LICENSE": Category.GOV_ID,
    "US_PASSPORT": Category.GOV_ID,
    "IP_ADDRESS": Category.IP,
    "URL": Category.URL,
    "CRYPTO": Category.CRYPTO,
}


class PresidioDetector:
    name = "presidio"

    def __init__(
        self,
        language: str = "en",
        threshold: float = 0.55,
        spacy_model: str = "en_core_web_md",
    ):
        from presidio_analyzer import AnalyzerEngine, RecognizerRegistry
        from presidio_analyzer.nlp_engine import NlpEngineProvider

        # Optional offline patch: when tldextract is installed (typical with a
        # full Presidio stack), pin it to the bundled snapshot so Deep Scan
        # never phones home for the public-suffix list. Soft-import so a
        # partial install — or unit tests that mock only presidio_analyzer —
        # still construct. UrlRecognizer is removed below either way; Blackbar
        # already has an offline URL layer.
        try:
            import tldextract

            tldextract.extract = tldextract.TLDExtract(
                suffix_list_urls=(), cache_dir=None, fallback_to_snapshot=True
            )
        except ImportError:
            pass

        provider = NlpEngineProvider(
            nlp_configuration={
                "nlp_engine_name": "spacy",
                "models": [{"lang_code": language, "model_name": spacy_model}],
            }
        )
        registry = RecognizerRegistry(supported_languages=[language])
        registry.load_predefined_recognizers(languages=[language])
        registry.remove_recognizer("UrlRecognizer", language=language)
        self.analyzer = AnalyzerEngine(
            nlp_engine=provider.create_engine(),
            registry=registry,
            supported_languages=[language],
        )
        self.language = language
        self.threshold = threshold

    def detect(self, text: str) -> list[TextSpan]:
        out: list[TextSpan] = []
        for result in self.analyzer.analyze(
            text=text, language=self.language, score_threshold=self.threshold
        ):
            category = _ENTITY_MAP.get(result.entity_type)
            if category is None:
                continue
            start, end = _trim(text, result.start, result.end)
            if start >= end or "\f" in text[start:end]:
                continue
            if category is Category.DATE:
                # Presidio's DATE_TIME is flat; apply the same personal vs
                # operative split the regex layer uses.
                category = classify_date(text, start, end)
            out.append(
                TextSpan(
                    start=start,
                    end=end,
                    text=text[start:end],
                    category=category,
                    confidence=float(result.score),
                    sources=[Source.NER],
                )
            )
        return out
